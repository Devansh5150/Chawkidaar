import subprocess
import sys

import pytest
from typer.testing import CliRunner

from chawkidaar.agents import AgentAdapter, AgentError, create_agent
from chawkidaar.config import AgentConfig, ProjectConfig
from chawkidaar.loops.events import EventBus
from chawkidaar.loops.runner import RunError, TaskRunner
from chawkidaar.loops.runs import RunLock, RunStore
from chawkidaar.loops.state_machine import LoopState
from chawkidaar.loops.verifier import Verifier
from chawkidaar.loops.watch import Watcher
from chawkidaar.loops.workspace import WorkspaceError, git
from chawkidaar.main import app
from chawkidaar.utils.process import run_process

PY = f'"{sys.executable}"'
# Passes when answer.txt says 42, and leaves litter behind, as test tools do.
CHECK = """import sys
open("litter.tmp", "w").write("x")
sys.exit(open("answer.txt").read() != "42")
"""


class Scripted(AgentAdapter):
    """Writes one answer per call."""

    def __init__(self, *answers):
        super().__init__(AgentConfig())
        self.answers = list(answers)
        self.prompts = []

    def _call(self, prompt, cwd):
        raise NotImplementedError

    def run(self, prompt, cwd):
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        if answer is not None:
            (cwd / "answer.txt").write_text(answer)
        return "done"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    (root / "answer.txt").write_text("0")
    (root / "check.py").write_text(CHECK)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    return root


def make(project, *answers, retries=2, bus=None):
    config = ProjectConfig.model_validate({
        "project": {"name": "shop"},
        "loop": {"max_retries": retries},
        "verification": {
            "test_command": f"{PY} check.py",
            "lint_command": "",
            "type_check_command": "",
        },
    })
    agent = Scripted(*answers)
    return TaskRunner(project, config, bus, agent), agent


def branches(project):
    return git(project, "branch", "--list", "chawkidaar/*")


def test_approved_work_lands_on_its_own_branch(project):
    runner, _ = make(project, "42")
    assert runner.run("Set the answer")
    assert runner.engine.current_state == LoopState.WAITING_FOR_APPROVAL
    assert (project / "answer.txt").read_text() == "0"
    runner.finish(True)
    branch = runner.workspace().branch
    assert git(project, "show", f"{branch}:answer.txt") == "42"
    files = git(project, "diff", "--name-only", "HEAD", branch).splitlines()
    assert files == ["answer.txt"], "what the checks left behind must stay out"
    assert (project / "answer.txt").read_text() == "0"
    assert git(project, "status", "--porcelain") == ""
    assert not runner.workspace().path.exists()


def test_failure_goes_back_to_the_agent(project):
    runner, agent = make(project, "7", "42")
    assert runner.run("Set the answer")
    assert runner.record.attempts == 2
    assert "a check failed" not in agent.prompts[0]
    assert "a check failed" in agent.prompts[1]


def test_gives_up_and_can_be_cleared(project):
    runner, agent = make(project, "1", "2", "3", retries=2)
    assert not runner.run("Set the answer")
    assert len(agent.prompts) == 3
    assert runner.record.status == "failed"
    assert runner.workspace().path.exists()
    runner.discard_failed()
    assert branches(project) == ""


def test_next_run_clears_the_failed_one(project):
    make(project, "1", retries=0)[0].run("Set the answer")
    again, _ = make(project, "42")
    assert again.run("Try again")
    assert len(branches(project).splitlines()) == 1


def test_rejected_work_disappears(project):
    runner, _ = make(project, "42")
    runner.run("Set the answer")
    runner.finish(False)
    assert branches(project) == ""
    assert not runner.workspace().path.exists()
    assert runner.engine.current_state == LoopState.IDLE
    with pytest.raises(RunError):
        runner.finish(True)


def test_agent_that_changes_nothing_fails(project):
    runner, _ = make(project, None)
    assert not runner.run("Set the answer")
    assert "changed nothing" in runner.record.reason
    assert branches(project) == ""


@pytest.mark.parametrize("trouble", [AgentError("no luck"), KeyboardInterrupt()])
def test_stopped_run_does_not_block_the_next(project, trouble):
    runner, _ = make(project, trouble)
    with pytest.raises(type(trouble)):
        runner.run("Set the answer")
    assert runner.record.status == "failed"
    again, _ = make(project, "42")
    assert again.run("Again")


def test_waiting_run_survives_a_restart_and_blocks_new_ones(project):
    make(project, "42")[0].run("Set the answer")
    fresh, _ = make(project, "42")
    with pytest.raises(RunError):
        fresh.run("Something else")
    fresh.store.decide(fresh.record.run_id, True)
    assert fresh.wait(pause=0) is True
    assert fresh.record.status == "approved"


def test_crash_in_the_middle_recovers(project):
    runner, _ = make(project, "42")
    runner.engine.start_loop()
    fresh, _ = make(project, "42")
    assert fresh.engine.current_state == LoopState.RUNNING
    assert fresh.run("Set the answer")


def test_decision_for_another_run_is_ignored(project):
    store = RunStore(project)
    store.decide("old", True)
    assert store.take_decision("new") is None


def test_events_arrive_in_order(project):
    seen, bus = [], EventBus()
    bus.subscribe(None, lambda e: seen.append(e.event_type))
    make(project, "42", bus=bus)[0].run("Set the answer")
    names = [s for s in seen if s not in ("StateChanged", "NotificationRequested")]
    assert names == [
        "LoopStarted",
        "VerificationStarted",
        "VerificationPassed",
        "WaitingForApproval",
    ]


def test_needs_a_git_project(tmp_path):
    with pytest.raises(WorkspaceError):
        make(tmp_path, "42")[0].run("Set the answer")


def test_only_one_run_at_a_time(tmp_path):
    first, second = RunLock(tmp_path), RunLock(tmp_path)
    assert first.acquire()
    assert not second.acquire()
    first.release()
    assert second.acquire()
    second.release()


def test_slow_program_is_stopped(tmp_path):
    result = run_process(f'{PY} -c "import time; time.sleep(30)"', tmp_path, 1)
    assert result.timed_out and not result.ok


def test_telegram_secrets_stay_out_of_other_programs(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAWKIDAAR_TELEGRAM_BOT_TOKEN", "secret-token")
    result = run_process(f'{PY} -c "import os; print(dict(os.environ))"', tmp_path, 20)
    assert result.ok and "secret-token" not in result.output


def test_custom_agent_gets_the_task_on_stdin(tmp_path):
    code = "import sys; open('got.txt','w').write(sys.stdin.read())"
    (tmp_path / "agent.py").write_text(code)
    config = AgentConfig(agent_type="custom", command=f"{PY} agent.py")
    create_agent(config).run("hello", tmp_path)
    assert (tmp_path / "got.txt").read_text() == "hello"


def test_missing_agent_is_explained(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(AgentError, match="not installed"):
        create_agent(AgentConfig(agent_type="claude")).run("hi", tmp_path)


def test_watcher_only_speaks_when_things_change(project):
    said = []
    runner, _ = make(project)
    watcher = Watcher(project, runner.verifier, said.append)
    for answer in ("42", "42", "7", "7", "42"):
        (project / "answer.txt").write_text(answer)
        watcher.check()
    assert [s.split(".")[0].split(":")[0] for s in said] == [
        "Watching",
        "Checks are failing",
        "Checks pass again",
    ]


def test_no_checks_passes(tmp_path):
    config = ProjectConfig.model_validate({
        "verification": {
            "test_command": "",
            "lint_command": " ",
            "type_check_command": "",
        }
    })
    assert Verifier(config.verification).run(tmp_path).passed


def test_command_line_from_task_to_merge(project):
    (project / "chawkidaar.yaml").write_text(
        "agent: {agent_type: mock}\n"
        "verification: {test_command: '', lint_command: '', type_check_command: ''}\n"
    )
    cli = CliRunner()

    def call(*args):
        return cli.invoke(app, [*args, "-C", str(project)])

    result = call("run", "Say hi", "--no-wait")
    assert result.exit_code == 0, result.output
    assert "waiting" in call("status").output
    assert call("run", "Another", "--no-wait").exit_code == 1
    result = call("approve")
    assert result.exit_code == 0, result.output
    branch = branches(project).strip()
    git(project, "merge", "-q", branch)
    assert (project / "CHAWKIDAAR_MOCK.md").exists()
    assert call("approve").exit_code == 1


def test_init_never_replaces_a_config(project):
    cli = CliRunner()
    assert cli.invoke(app, ["init", "-C", str(project)]).exit_code == 0
    assert cli.invoke(app, ["init", "-C", str(project)]).exit_code == 1


def test_run_as_a_module():
    result = subprocess.run(
        [sys.executable, "-m", "chawkidaar.main", "--help"], capture_output=True
    )
    assert result.returncode == 0

"""Takes one task from start to decision: agent, checks, retry, then a person."""

import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from chawkidaar.agents import AgentAdapter, build_prompt, create_agent
from chawkidaar.config.schema import ProjectConfig
from chawkidaar.loops.engine import LoopEngine
from chawkidaar.loops.events import EventBus
from chawkidaar.loops.persistence import FileStatePersistence
from chawkidaar.loops.runs import RunRecord, RunStore
from chawkidaar.loops.state_machine import LoopState
from chawkidaar.loops.verifier import VerificationReport, Verifier
from chawkidaar.loops.workspace import Workspace

Decider = Callable[[str], Optional[bool]]


class RunError(Exception):
    """The run cannot go on."""


class TaskRunner:
    """Drives the LoopEngine for one project. Hold a RunLock while using it."""

    def __init__(
        self,
        project: Path,
        config: ProjectConfig,
        event_bus: Optional[EventBus] = None,
        agent: Optional[AgentAdapter] = None,
    ):
        self.project = Path(project).resolve()
        self.config = config
        self.store = RunStore(self.project)
        self.agent = agent or create_agent(config.agent)
        self.verifier = Verifier(config.verification, config.agent.timeout_seconds)
        self.engine = LoopEngine(
            active_project=config.project.name,
            persistence=FileStatePersistence(
                self.project / config.loop.state_file_path
            ),
            event_bus=event_bus,
        )
        self.record = self.store.load()
        self.report = VerificationReport()

    def workspace(self) -> Workspace:
        if not self.record:
            raise RunError("There is no run yet.")
        return Workspace(self.project, self.record.run_id, self.record.base)

    def _save(self, **changes) -> None:
        for name, value in changes.items():
            setattr(self.record, name, value)
        self.store.save(self.record)

    def _ready(self) -> None:
        """Get the engine to a state that a loop can start from."""
        state = self.engine.current_state
        if state in (LoopState.IDLE, LoopState.APPROVED, LoopState.FAILED):
            return
        if state != LoopState.ROLLBACK:
            self.engine.fail("The last run was interrupted.")
        self.engine.transition_to(LoopState.IDLE)

    def run(self, task: str) -> bool:
        """Work on a task until its checks pass. True means it awaits a decision."""
        if not task.strip():
            raise RunError("The task is empty.")
        if self.record and self.record.status == "waiting":
            raise RunError(
                f"Run {self.record.run_id} is waiting for you. "
                "Approve or reject it first."
            )
        if self.record and self.record.status in ("failed", "running"):
            self.discard_failed()
        self._ready()
        run_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
        workspace = Workspace(self.project, run_id)
        workspace.create()
        self.record = RunRecord(run_id, task.strip(), workspace.base)
        self._save()

        limit = min(self.config.loop.max_retries + 1, self.config.agent.max_loops)
        failure = ""
        try:
            for attempt in range(1, limit + 1):
                self._save(attempts=attempt)
                self.engine.start_loop({"attempt": attempt})
                prompt = build_prompt(task, self.verifier.commands, failure)
                self.engine.execute_step(
                    "agent", self.agent.run, prompt, workspace.path
                )
                changes = workspace.changes()
                if not changes:
                    self.engine.fail("The agent changed nothing.")
                    self._save(status="failed", reason="The agent changed nothing.")
                    workspace.discard()
                    return False
                self._save(changes=changes)
                if self._check(workspace):
                    self._save(status="waiting")
                    self.engine.request_approval()
                    return True
                failure = self.report.failure
                self.engine.transition_to(LoopState.IDLE)
        except BaseException as err:
            if self.engine.current_state not in (LoopState.FAILED, LoopState.IDLE):
                self.engine.fail(str(err) or type(err).__name__)
            self._save(status="failed", reason=str(err) or type(err).__name__)
            raise
        # The copy stays, so that you can look at what went wrong.
        self._save(
            status="failed", reason=f"Checks still failed after {limit} attempts."
        )
        return False

    def _check(self, workspace: Workspace) -> bool:
        if not self.config.loop.auto_verify:
            self._save(checks="checks are switched off")
            return self.engine.verify()

        def verify() -> bool:
            self.report = self.verifier.run(workspace.path)
            workspace.tidy()
            self._save(checks=self.report.summary())
            return self.report.passed

        return self.engine.verify(verify)

    def wait(self, *deciders: Decider, pause: float = 1.0) -> bool:
        """Wait for a person. Each decider answers True, False or None."""
        run_id = self.record.run_id
        while True:
            for ask in (self.store.take_decision, *deciders):
                answer = ask(run_id)
                if answer is not None:
                    self.finish(answer)
                    return answer
            time.sleep(pause)

    def finish(self, approved: bool) -> None:
        """Carry out the decision."""
        if not self.record or self.record.status != "waiting":
            raise RunError("Nothing is waiting for a decision.")
        workspace = self.workspace()
        if approved:
            title = self.record.task.splitlines()[0][:72]
            workspace.commit(f"{title}\n\nMade by Chawkidaar, run {workspace.run_id}.")
            self._save(status="approved")
            self.engine.approve()
        else:
            workspace.discard()
            self._save(status="rejected")
            self.engine.rollback(workspace.run_id)
            self.engine.transition_to(LoopState.IDLE)

    def discard_failed(self) -> None:
        """Remove what a failed run left behind."""
        if not self.record or self.record.status not in ("failed", "running"):
            raise RunError("There is no failed run to clear.")
        self.workspace().discard()
        self._save(status="rejected")
        self._ready()

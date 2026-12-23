"""Coding agents that Chawkidaar can hand a task to.

Each adapter runs one command-line agent in one folder and reports how it went.
"""

import shutil
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, List, Type

from chawkidaar.config.schema import AgentConfig
from chawkidaar.utils.process import ProcessResult, run_process

MAX_PROMPT = 24_000  # Windows allows about 32,000 characters in a command line.


class AgentError(Exception):
    """The agent could not be started, failed, or ran out of time."""


class AgentAdapter(ABC):
    """One coding agent."""

    def __init__(self, config: AgentConfig):
        self.config = config

    @abstractmethod
    def _call(self, prompt: str, cwd: Path) -> ProcessResult:
        """Run the agent once."""

    def run(self, prompt: str, cwd: Path) -> str:
        """Run the agent and return what it said. Raises AgentError if it fails."""
        result = self._call(prompt[:MAX_PROMPT], cwd)
        if result.timed_out:
            seconds = self.config.timeout_seconds
            raise AgentError(f"The agent was stopped after {seconds} seconds.")
        if result.exit_code != 0:
            tail = result.output.strip()[-800:]
            raise AgentError(f"The agent ended with code {result.exit_code}: {tail}")
        return result.output.strip()

    def _find(self, program: str) -> str:
        path = shutil.which(program)
        if not path:
            raise AgentError(f"'{program}' is not installed or not on the PATH.")
        return path


class ClaudeAgent(AgentAdapter):
    """Claude Code. It may edit files; anything riskier is refused, not asked."""

    def _call(self, prompt: str, cwd: Path) -> ProcessResult:
        command = [self._find("claude"), "-p", "--permission-mode", "acceptEdits"]
        # The default model name in the config belongs to another agent.
        if self.config.model.startswith(("claude", "opus", "sonnet", "haiku")):
            command += ["--model", self.config.model]
        return run_process(command, cwd, self.config.timeout_seconds, stdin=prompt)


class AntigravityAgent(AgentAdapter):
    """Google Antigravity's command line, `agy`."""

    def _call(self, prompt: str, cwd: Path) -> ProcessResult:
        command = [self._find("agy"), "--mode", "accept-edits"]
        command += ["--model", self.config.model, "--print", prompt]
        return run_process(command, cwd, self.config.timeout_seconds)


class CustomAgent(AgentAdapter):
    """Any command that reads the task from standard input and edits the folder."""

    def _call(self, prompt: str, cwd: Path) -> ProcessResult:
        if not self.config.command.strip():
            raise AgentError("Set agent.command to use a custom agent.")
        return run_process(
            self.config.command, cwd, self.config.timeout_seconds, stdin=prompt
        )


class MockAgent(AgentAdapter):
    """Writes the task to a file. For trying Chawkidaar without an AI."""

    def _call(self, prompt: str, cwd: Path) -> ProcessResult:
        (cwd / "CHAWKIDAAR_MOCK.md").write_text(prompt, encoding="utf-8")
        return ProcessResult(0, "Wrote CHAWKIDAAR_MOCK.md")


ADAPTERS: Dict[str, Type[AgentAdapter]] = {
    "claude": ClaudeAgent,
    "antigravity": AntigravityAgent,
    "custom": CustomAgent,
    "mock": MockAgent,
}


def create_agent(config: AgentConfig) -> AgentAdapter:
    """Build the adapter named in the config."""
    return ADAPTERS[config.agent_type](config)


def build_prompt(task: str, checks: List[str], failure: str = "") -> str:
    """Write the task for the agent, with the last failure if there was one."""
    parts = [
        "You are working alone in a git copy of a project. Edit the files to finish "
        "this task and nothing beyond it. Do not commit, push or switch branches.",
        f"TASK\n{task.strip()}",
    ]
    if checks:
        listed = "\n".join(f"- {c}" for c in checks)
        parts.append(
            "These checks run after you finish. Do not weaken or delete tests to "
            f"pass them.\n{listed}"
        )
    if failure:
        parts.append(
            "Your last attempt is still in the folder, and a check failed. Fix the "
            f"cause. Output of the failed check:\n{failure}"
        )
    return "\n\n".join(parts)

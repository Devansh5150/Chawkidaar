"""Runs a project's own checks: linter, types and tests."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from chawkidaar.config.schema import VerificationConfig
from chawkidaar.utils.process import run_process

TAIL = 6_000  # The end of a test log is where the failure is.


@dataclass
class CheckResult:
    """How one check went."""

    name: str
    command: str
    passed: bool
    output: str = ""


@dataclass
class VerificationReport:
    """How all the checks went."""

    results: List[CheckResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(r.passed for r in self.results)

    @property
    def failure(self) -> str:
        """The first failed check, with the end of its output."""
        for r in self.results:
            if not r.passed:
                return f"$ {r.command}\n{r.output}"
        return ""

    def summary(self) -> str:
        """One line, such as 'lint passed, tests failed'."""
        if not self.results:
            return "no checks are set up"
        words = {True: "passed", False: "failed"}
        return ", ".join(f"{r.name} {words[r.passed]}" for r in self.results)


class Verifier:
    """Runs the commands from the config, stopping at the first failure."""

    def __init__(self, config: VerificationConfig, timeout: float = 600):
        self.timeout = timeout
        self.checks = [
            (name, command.strip())
            for name, command in (
                ("lint", config.lint_command),
                ("types", config.type_check_command),
                ("tests", config.test_command),
            )
            if command.strip()
        ]

    @property
    def commands(self) -> List[str]:
        return [command for _, command in self.checks]

    def run(self, cwd: Path) -> VerificationReport:
        report = VerificationReport()
        for name, command in self.checks:
            # So that Python tests import this copy, not an installed one.
            result = run_process(
                command, cwd, self.timeout, env={"PYTHONPATH": str(cwd)}
            )
            output = result.output.strip()[-TAIL:]
            if result.timed_out:
                output += f"\nStopped after {self.timeout:g} seconds."
            report.results.append(CheckResult(name, command, result.ok, output))
            if not result.ok:
                break
        return report

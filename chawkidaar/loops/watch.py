"""Keeps an eye on a project: runs its checks and speaks up when they change."""

from pathlib import Path
from typing import Callable, Optional

from chawkidaar.loops.verifier import Verifier


class Watcher:
    """Reports the first result, and after that only a change."""

    def __init__(self, project: Path, verifier: Verifier, tell: Callable[[str], None]):
        self.project = Path(project)
        self.verifier = verifier
        self.tell = tell
        self.last: Optional[bool] = None

    def check(self) -> bool:
        report = self.verifier.run(self.project)
        if report.passed != self.last:
            if not report.passed:
                self.tell(f"Checks are failing.\n\n{report.failure[-1500:]}")
            elif self.last is False:
                self.tell(f"Checks pass again: {report.summary()}.")
            else:
                self.tell(f"Watching. All good: {report.summary()}.")
        self.last = report.passed
        return report.passed

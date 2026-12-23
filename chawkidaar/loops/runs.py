"""What Chawkidaar remembers about the current run, on disk."""

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional


@dataclass
class RunRecord:
    """One task, from start to decision."""

    run_id: str
    task: str
    base: str = ""
    status: str = "running"  # running, waiting, approved, rejected or failed
    attempts: int = 0
    checks: str = ""
    changes: List[str] = field(default_factory=list)
    reason: str = ""


class RunStore:
    """Files under .chawkidaar/ that the commands share."""

    def __init__(self, project: Path):
        self.folder = Path(project) / ".chawkidaar"
        self._record = self.folder / "run.json"
        self._decision = self.folder / "decision.json"

    def _write(self, path: Path, data: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def save(self, record: RunRecord) -> None:
        self._write(self._record, asdict(record))

    def load(self) -> Optional[RunRecord]:
        try:
            return RunRecord(**json.loads(self._record.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return None

    def decide(self, run_id: str, approved: bool) -> None:
        """Leave a decision for the run that is waiting in another window."""
        self._write(self._decision, {"run_id": run_id, "approved": approved})

    def take_decision(self, run_id: str) -> Optional[bool]:
        """Pick up a decision, if there is one for this run."""
        try:
            data = json.loads(self._decision.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        self._decision.unlink(missing_ok=True)
        return bool(data["approved"]) if data.get("run_id") == run_id else None


class RunLock:
    """Lets one run at a time work on a project. The system frees it on a crash."""

    def __init__(self, project: Path):
        self.path = Path(project) / ".chawkidaar" / "lock"
        self._file = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._file = handle
        return True

    def release(self) -> None:
        if self._file:
            if os.name == "nt":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            self._file.close()
            self._file = None

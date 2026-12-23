"""Run outside programs with a time limit, without leaving any of them behind."""

import os
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Union

# Kept from the agent and from the project's own checks: they have no use for these.
PRIVATE_PREFIX = "CHAWKIDAAR_TELEGRAM_"


@dataclass
class ProcessResult:
    """What a finished (or stopped) program left behind."""

    exit_code: int
    output: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


def clean_env(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Copy of the environment without Chawkidaar's own secrets."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(PRIVATE_PREFIX)}
    env.update(extra or {})
    return env


def _stop_tree(proc: subprocess.Popen) -> None:
    """Stop a program and everything that it started."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.poll() is None:
        proc.kill()


def run_process(
    command: Union[str, List[str]],
    cwd: Path,
    timeout: float,
    stdin: str = "",
    env: Optional[Dict[str, str]] = None,
) -> ProcessResult:
    """Run a command. A string goes through the shell; a list does not."""
    proc = subprocess.Popen(
        command,
        shell=isinstance(command, str),
        cwd=cwd,
        env=clean_env(env),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=os.name != "nt",
    )
    try:
        output, _ = proc.communicate(input=stdin, timeout=timeout)
        return ProcessResult(proc.returncode, output or "")
    except subprocess.TimeoutExpired:
        _stop_tree(proc)
        output, _ = proc.communicate()
        return ProcessResult(-1, output or "", timed_out=True)
    except BaseException:
        _stop_tree(proc)
        raise

"""A separate git copy of the project for the agent to work in.

The agent never touches the folder that you work in. Its changes live on their own
branch, in a git worktree under .chawkidaar/, until you approve or reject them.
"""

import subprocess
from pathlib import Path
from typing import List


class WorkspaceError(Exception):
    """Git refused, or the project is not ready for a run."""


def git(cwd: Path, *args: str) -> str:
    """Run git and return its output, or raise WorkspaceError."""
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        why = (result.stderr or result.stdout).strip()
        raise WorkspaceError(f"git {args[0]}: {why}")
    return result.stdout.strip()


class Workspace:
    """One run's branch and worktree."""

    def __init__(self, project: Path, run_id: str, base: str = ""):
        self.project = Path(project).resolve()
        self.run_id = run_id
        self.branch = f"chawkidaar/{run_id}"
        self.path = self.project / ".chawkidaar" / "worktrees" / run_id
        self.base = base

    def create(self) -> None:
        """Make the copy from the last commit."""
        try:
            top = Path(git(self.project, "rev-parse", "--show-toplevel")).resolve()
            self.base = git(self.project, "rev-parse", "--verify", "HEAD")
        except WorkspaceError as err:
            raise WorkspaceError(
                "Chawkidaar needs a git project with at least one commit."
            ) from err
        if top != self.project:
            raise WorkspaceError(f"Run it from the top of the project: {top}")
        self._ignore_own_files()
        git(self.project, "worktree", "add", "-b", self.branch, str(self.path), "HEAD")

    def _ignore_own_files(self) -> None:
        """Keep .chawkidaar/ out of git status, without editing .gitignore."""
        exclude = Path(git(self.project, "rev-parse", "--git-path", "info/exclude"))
        if not exclude.is_absolute():
            exclude = self.project / exclude
        text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        if ".chawkidaar/" not in text.splitlines():
            exclude.parent.mkdir(parents=True, exist_ok=True)
            joint = "" if not text or text.endswith("\n") else "\n"
            exclude.write_text(f"{text}{joint}.chawkidaar/\n", encoding="utf-8")

    def changes(self) -> List[str]:
        """Stage the agent's work and list the files, one 'M path' line each."""
        git(self.path, "add", "-A")
        out = git(self.path, "diff", "--cached", "--name-status", self.base)
        return out.splitlines()

    def diff(self) -> str:
        """The staged change as a patch."""
        return git(self.path, "diff", "--cached", self.base)

    def tidy(self) -> None:
        """Drop what the checks left behind, back to exactly what was staged."""
        git(self.path, "checkout-index", "--all", "--force")
        git(self.path, "clean", "-fdq")

    def commit(self, message: str) -> None:
        """Save the staged change on the run's branch and remove the copy."""
        if git(self.path, "diff", "--cached", "--name-only"):
            git(self.path, "commit", "-m", message)
        git(self.project, "worktree", "remove", "--force", str(self.path))

    def discard(self) -> None:
        """Remove the copy and its branch. The project folder is not touched."""
        if self.path.exists():
            git(self.project, "worktree", "remove", "--force", str(self.path))
        git(self.project, "worktree", "prune")
        if git(self.project, "branch", "--list", self.branch):
            git(self.project, "branch", "-D", self.branch)

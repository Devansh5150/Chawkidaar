"""Finds a project's settings, and writes a first config file for it."""

import json
import os
import shutil
from pathlib import Path
from typing import Dict

import yaml
from dotenv import dotenv_values

from chawkidaar.config import ConfigManager, ProjectConfig

CONFIG_NAME = "chawkidaar.yaml"


def load_project_config(project: Path) -> ProjectConfig:
    """Read chawkidaar.yaml, plus CHAWKIDAAR_* values from the project's .env."""
    # Only our own names: the rest of .env belongs to the project, not to the agent.
    for name, value in dotenv_values(project / ".env").items():
        if name.startswith("CHAWKIDAAR_") and value is not None:
            os.environ.setdefault(name, value)
    path = project / CONFIG_NAME
    if path.exists():
        return ConfigManager().load_config(path)
    return ConfigManager.get_default_config()


def guess_checks(project: Path) -> Dict[str, str]:
    """Pick checks that this project can really run."""
    checks = {"test_command": "", "lint_command": "", "type_check_command": ""}
    package = project / "package.json"
    if package.exists():
        try:
            scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts", {})
        except ValueError:
            scripts = {}
        if "no test specified" not in scripts.get("test", "no test specified"):
            checks["test_command"] = "npm test"
        if "lint" in scripts:
            checks["lint_command"] = "npm run lint"
    if any((project / f).exists() for f in ("pyproject.toml", "setup.py", "tests")):
        if not checks["test_command"] and (project / "tests").exists():
            checks["test_command"] = "python -m pytest -q"
        if not checks["lint_command"] and shutil.which("ruff"):
            checks["lint_command"] = "ruff check ."
    return checks


def guess_agent() -> str:
    """The first agent that is installed."""
    for kind, program in (("claude", "claude"), ("antigravity", "agy")):
        if shutil.which(program):
            return kind
    return "mock"


def write_config(project: Path) -> Path:
    """Write chawkidaar.yaml. Never replaces one that is there."""
    path = project / CONFIG_NAME
    agent = guess_agent()
    data = {
        "project": {"name": project.name},
        "agent": {
            "agent_type": agent,
            "model": "sonnet" if agent == "claude" else "gemini-3.6-flash",
            "timeout_seconds": 600,
        },
        "loop": {"max_retries": 3},
        "verification": guess_checks(project),
    }
    with open(path, "x", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False)
    return path

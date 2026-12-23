"""Unit tests for environment variable overrides and secret redaction."""

from pathlib import Path

import pytest

from chawkidaar.config.env import EnvConfigResolver, redact_config_dict
from chawkidaar.config.exceptions import (
    ConfigValidationError,
    InvalidConfigFormatError,
)
from chawkidaar.config.manager import ConfigManager


def test_env_override_beats_file_value(monkeypatch, tmp_path: Path):
    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text("agent:\n  model: file-model-v1\n", encoding="utf-8")

    monkeypatch.setenv("CHAWKIDAAR_AGENT_MODEL", "env-model-v2")

    mgr = ConfigManager()
    cfg = mgr.load_config(yaml_file)

    assert cfg.agent.model == "env-model-v2"


def test_missing_env_preserves_file_and_default_value(tmp_path: Path):
    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text("agent:\n  model: file-model-v1\n", encoding="utf-8")

    mgr = ConfigManager()
    cfg = mgr.load_config(yaml_file)

    assert cfg.agent.model == "file-model-v1"
    assert cfg.agent.max_loops == 10  # default preserved


def test_multiple_simultaneous_env_overrides(monkeypatch, tmp_path: Path):
    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(
        "project:\n  name: OldName\nagent:\n  max_loops: 5\n", encoding="utf-8"
    )

    monkeypatch.setenv("CHAWKIDAAR_PROJECT_NAME", "NewName")
    monkeypatch.setenv("CHAWKIDAAR_AGENT_MAX_LOOPS", "25")
    monkeypatch.setenv("CHAWKIDAAR_LOOP_AUTO_VERIFY", "false")

    mgr = ConfigManager()
    cfg = mgr.load_config(yaml_file)

    assert cfg.project.name == "NewName"
    assert cfg.agent.max_loops == 25
    assert cfg.loop.auto_verify is False


@pytest.mark.parametrize(
    "bool_str, expected",
    [
        ("true", True),
        ("TRUE", True),
        ("True", True),
        ("1", True),
        ("yes", True),
        ("YES", True),
        ("on", True),
        ("false", False),
        ("FALSE", False),
        ("0", False),
        ("no", False),
        ("NO", False),
        ("off", False),
    ],
)
def test_boolean_conversion_casing_and_variants(monkeypatch, bool_str, expected):
    monkeypatch.setenv("CHAWKIDAAR_LOOP_AUTO_VERIFY", bool_str)
    res = EnvConfigResolver.apply_overrides({})
    assert res["loop"]["auto_verify"] is expected


def test_integer_conversion(monkeypatch):
    monkeypatch.setenv("CHAWKIDAAR_AGENT_MAX_LOOPS", "42")
    res = EnvConfigResolver.apply_overrides({})
    assert res["agent"]["max_loops"] == 42


def test_invalid_boolean_string_fails_loudly(monkeypatch):
    monkeypatch.setenv("CHAWKIDAAR_LOOP_AUTO_VERIFY", "not_a_bool")
    with pytest.raises(InvalidConfigFormatError) as exc_info:
        EnvConfigResolver.apply_overrides({})

    assert "CHAWKIDAAR_LOOP_AUTO_VERIFY" in str(exc_info.value)
    assert "Expected 'true' or 'false'" in str(exc_info.value)


def test_invalid_integer_string_fails_loudly(monkeypatch):
    monkeypatch.setenv("CHAWKIDAAR_AGENT_MAX_LOOPS", "abc")
    with pytest.raises(InvalidConfigFormatError) as exc_info:
        EnvConfigResolver.apply_overrides({})

    assert "CHAWKIDAAR_AGENT_MAX_LOOPS" in str(exc_info.value)
    assert "Expected an integer" in str(exc_info.value)


def test_telegram_secret_redaction():
    config_dict = {
        "telegram": {
            "enabled": True,
            "bot_token": "secret_token_123456",
            "chat_id": "secret_chat_789",
        }
    }
    redacted = redact_config_dict(config_dict)

    assert redacted["telegram"]["bot_token"] == "***REDACTED***"
    assert redacted["telegram"]["chat_id"] == "***REDACTED***"
    # Original dict is untouched
    assert config_dict["telegram"]["bot_token"] == "secret_token_123456"


def test_redaction_does_not_modify_runtime_project_config(monkeypatch):
    monkeypatch.setenv("CHAWKIDAAR_TELEGRAM_ENABLED", "true")
    monkeypatch.setenv("CHAWKIDAAR_TELEGRAM_BOT_TOKEN", "super_secret_bot_token")
    monkeypatch.setenv("CHAWKIDAAR_TELEGRAM_CHAT_ID", "123456789")

    cfg = ConfigManager.get_default_config()

    # Actual runtime object retains secret token
    assert cfg.telegram.bot_token == "super_secret_bot_token"
    assert cfg.telegram.chat_id == "123456789"

    # Redacted helper masks secrets
    redacted_dict = ConfigManager.get_redacted_dict(cfg)
    assert redacted_dict["telegram"]["bot_token"] == "***REDACTED***"
    assert redacted_dict["telegram"]["chat_id"] == "***REDACTED***"
    assert cfg.telegram.bot_token == "super_secret_bot_token"


def test_semantic_validation_occurs_after_env_overrides(monkeypatch, tmp_path: Path):
    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(
        "telegram:\n  enabled: false\n  bot_token: ''\n  chat_id: ''\n",
        encoding="utf-8",
    )

    # Enabling Telegram via env var without credentials triggers ConfigValidationError
    monkeypatch.setenv("CHAWKIDAAR_TELEGRAM_ENABLED", "true")

    mgr = ConfigManager()
    with pytest.raises(ConfigValidationError) as exc_info:
        mgr.load_config(yaml_file)

    assert "bot_token is required" in str(exc_info.value)

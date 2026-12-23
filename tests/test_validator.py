"""Unit tests for semantic configuration validation and ConfigValidator."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from chawkidaar.config.exceptions import ConfigValidationError
from chawkidaar.config.manager import ConfigManager
from chawkidaar.config.schema import AgentConfig, ProjectConfig, ProjectMetadata
from chawkidaar.config.validator import ConfigValidator, validate_config


def test_valid_config_passes_validation():
    config = ProjectConfig()
    # Should not raise exception
    validate_config(config)
    ConfigValidator.validate(config)


def test_empty_project_name_raises_pydantic_validation_error():
    with pytest.raises(ValidationError):
        ProjectMetadata(name="   ")


def test_invalid_environment_raises_pydantic_validation_error():
    with pytest.raises(ValidationError):
        ProjectMetadata(environment="invalid_env")  # type: ignore


def test_invalid_agent_type_raises_pydantic_validation_error():
    with pytest.raises(ValidationError):
        AgentConfig(agent_type="unknown_agent")  # type: ignore


def test_empty_agent_model_raises_pydantic_validation_error():
    with pytest.raises(ValidationError):
        AgentConfig(model="  ")


def test_telegram_enabled_without_credentials_raises_semantic_error():
    config = ProjectConfig()
    config.telegram.enabled = True
    config.telegram.bot_token = ""
    config.telegram.chat_id = ""

    with pytest.raises(ConfigValidationError) as exc_info:
        ConfigValidator.validate(config)

    assert "bot_token is required" in str(exc_info.value)
    assert "chat_id is required" in str(exc_info.value)
    assert len(exc_info.value.errors) == 2


def test_unknown_notification_event_raises_semantic_error():
    config = ProjectConfig()
    config.telegram.notification_events.append("InvalidEventName")

    with pytest.raises(ConfigValidationError) as exc_info:
        ConfigValidator.validate(config)

    assert "Unknown event 'InvalidEventName'" in str(exc_info.value)


def test_invalid_state_file_extension_raises_semantic_error():
    config = ProjectConfig()
    config.loop.state_file_path = ".chawkidaar/state.txt"

    with pytest.raises(ConfigValidationError) as exc_info:
        ConfigValidator.validate(config)

    assert "must end in '.json'" in str(exc_info.value)


def test_multiple_simultaneous_semantic_errors_aggregated():
    config = ProjectConfig()
    config.telegram.enabled = True
    config.telegram.bot_token = ""
    config.telegram.chat_id = ""
    config.telegram.notification_events = ["BadEvent1", "BadEvent2"]
    config.loop.state_file_path = "state.yaml"

    with pytest.raises(ConfigValidationError) as exc_info:
        ConfigValidator.validate(config)

    # 2 Telegram credential errors + 2 event errors + 1 path error = 5 errors
    assert len(exc_info.value.errors) == 5
    assert "bot_token" in str(exc_info.value)
    assert "chat_id" in str(exc_info.value)
    assert "BadEvent1" in str(exc_info.value)
    assert "state.yaml" in str(exc_info.value)


def test_load_config_runs_semantic_validation(tmp_path: Path):
    invalid_file = tmp_path / "invalid_telegram.yaml"
    invalid_file.write_text(
        "telegram:\n  enabled: true\n  bot_token: ''\n  chat_id: ''\n",
        encoding="utf-8",
    )

    mgr = ConfigManager()
    with pytest.raises(ConfigValidationError) as exc_info:
        mgr.load_config(invalid_file)

    assert "bot_token is required" in str(exc_info.value)

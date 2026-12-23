"""Configuration module for Chawkidaar."""

from chawkidaar.config.env import EnvConfigResolver, redact_config_dict
from chawkidaar.config.exceptions import (
    ConfigError,
    ConfigFileNotFoundError,
    ConfigValidationError,
    InvalidConfigFormatError,
)
from chawkidaar.config.manager import ConfigManager
from chawkidaar.config.schema import (
    AgentConfig,
    LoopConfig,
    ProjectConfig,
    ProjectMetadata,
    TelegramConfig,
    VerificationConfig,
)
from chawkidaar.config.validator import ConfigValidator, validate_config

__all__ = [
    "ProjectConfig",
    "ProjectMetadata",
    "AgentConfig",
    "LoopConfig",
    "VerificationConfig",
    "TelegramConfig",
    "ConfigManager",
    "ConfigValidator",
    "validate_config",
    "EnvConfigResolver",
    "redact_config_dict",
    "ConfigError",
    "ConfigFileNotFoundError",
    "InvalidConfigFormatError",
    "ConfigValidationError",
]

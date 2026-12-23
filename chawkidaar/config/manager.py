"""Configuration Loader and Manager for Chawkidaar.

Provides loading and saving of ProjectConfig from YAML and JSON files, with
environment variable overrides, strict exception handling for missing files,
invalid syntax, structural failures, and domain semantic validation.
"""

import json
from pathlib import Path
from typing import Any, Dict, Optional

import yaml
from pydantic import ValidationError

from chawkidaar.config.env import EnvConfigResolver, redact_config_dict
from chawkidaar.config.exceptions import (
    ConfigFileNotFoundError,
    ConfigValidationError,
    InvalidConfigFormatError,
)
from chawkidaar.config.schema import ProjectConfig
from chawkidaar.config.validator import ConfigValidator


class ConfigManager:
    """Manages project configuration lifecycle supporting YAML and JSON files."""

    def __init__(self, config_path: Optional[str | Path] = None):
        self.config_path = Path(config_path) if config_path else None
        self._config: Optional[ProjectConfig] = None

    @property
    def config(self) -> ProjectConfig:
        """Return loaded ProjectConfig instance or load default if not initialized."""
        if self._config is None:
            if self.config_path and self.config_path.exists():
                self._config = self.load_config(self.config_path)
            else:
                self._config = self.get_default_config()
        return self._config

    @staticmethod
    def get_default_config() -> ProjectConfig:
        """Create and return default ProjectConfig after env overrides & validation."""
        raw_data = ProjectConfig().model_dump()
        overridden_data = EnvConfigResolver.apply_overrides(raw_data)
        cfg = ProjectConfig.model_validate(overridden_data)
        ConfigValidator.validate(cfg)
        return cfg

    @staticmethod
    def validate(config: ProjectConfig) -> None:
        """Run semantic domain validation on a ProjectConfig instance."""
        ConfigValidator.validate(config)

    @staticmethod
    def get_redacted_dict(config: ProjectConfig) -> Dict[str, Any]:
        """Return dict representation of config with sensitive values redacted."""
        return redact_config_dict(config.model_dump())

    def load_config(self, file_path: str | Path) -> ProjectConfig:
        """Load configuration from a YAML or JSON file.

        Sequence:
            1. File read & syntax parsing (YAML/JSON)
            2. Environment variable overrides (CHAWKIDAAR_*)
            3. Pydantic structural validation
            4. Semantic & cross-field domain validation

        Raises:
            ConfigFileNotFoundError: If the file path does not exist.
            InvalidConfigFormatError: If syntax parsing or env variable coercion fails.
            ConfigValidationError: If schema or semantic validation fails.
        """
        path = Path(file_path)
        if not path.exists():
            raise ConfigFileNotFoundError(str(path))

        ext = path.suffix.lower()
        try:
            with open(path, "r", encoding="utf-8") as f:
                if ext == ".json":
                    raw_data = json.load(f)
                else:
                    raw_data = yaml.safe_load(f)
        except (json.JSONDecodeError, yaml.YAMLError) as err:
            raise InvalidConfigFormatError(str(path), str(err)) from err
        except Exception as err:
            raise InvalidConfigFormatError(str(path), str(err)) from err

        if raw_data is None:
            raw_data = {}

        if not isinstance(raw_data, dict):
            raise InvalidConfigFormatError(
                str(path), "Configuration content must be a valid key-value mapping"
            )

        # Environment variable overrides
        overridden_data = EnvConfigResolver.apply_overrides(raw_data)

        try:
            parsed_config = ProjectConfig.model_validate(overridden_data)
        except ValidationError as err:
            raise ConfigValidationError(
                reason=str(err), errors=err.errors()
            ) from err

        # Semantic & cross-field validation
        ConfigValidator.validate(parsed_config)

        self._config = parsed_config
        return self._config

    def save_config(
        self, config: ProjectConfig, file_path: str | Path
    ) -> None:
        """Save ProjectConfig instance to a YAML or JSON file."""
        ConfigValidator.validate(config)

        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        ext = path.suffix.lower()
        data = config.model_dump()

        with open(path, "w", encoding="utf-8") as f:
            if ext == ".json":
                json.dump(data, f, indent=2)
            else:
                yaml.dump(data, f, default_flow_style=False, sort_keys=False)

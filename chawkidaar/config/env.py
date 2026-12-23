"""Environment Variable Override Resolver for Chawkidaar Configuration.

Maps CHAWKIDAAR_* environment variables to ProjectConfig fields with deterministic
type coercion, failure reporting, and secret redaction.
"""

import copy
import os
from typing import Any, Dict, List, Tuple

from chawkidaar.config.exceptions import InvalidConfigFormatError

# Explicit mapping table: (ENV_VAR_NAME, (section, field), expected_type)
ENV_MAPPINGS: List[Tuple[str, Tuple[str, str], type]] = [
    ("CHAWKIDAAR_PROJECT_NAME", ("project", "name"), str),
    ("CHAWKIDAAR_PROJECT_VERSION", ("project", "version"), str),
    ("CHAWKIDAAR_PROJECT_DESCRIPTION", ("project", "description"), str),
    ("CHAWKIDAAR_PROJECT_ENVIRONMENT", ("project", "environment"), str),
    ("CHAWKIDAAR_AGENT_TYPE", ("agent", "agent_type"), str),
    ("CHAWKIDAAR_AGENT_MODEL", ("agent", "model"), str),
    ("CHAWKIDAAR_AGENT_COMMAND", ("agent", "command"), str),
    ("CHAWKIDAAR_AGENT_MAX_LOOPS", ("agent", "max_loops"), int),
    ("CHAWKIDAAR_AGENT_TIMEOUT_SECONDS", ("agent", "timeout_seconds"), int),
    ("CHAWKIDAAR_LOOP_AUTO_VERIFY", ("loop", "auto_verify"), bool),
    ("CHAWKIDAAR_LOOP_MAX_RETRIES", ("loop", "max_retries"), int),
    ("CHAWKIDAAR_LOOP_STATE_FILE_PATH", ("loop", "state_file_path"), str),
    ("CHAWKIDAAR_LOOP_CHECKPOINT_DIR", ("loop", "checkpoint_dir"), str),
    ("CHAWKIDAAR_VERIFICATION_TEST_COMMAND", ("verification", "test_command"), str),
    ("CHAWKIDAAR_VERIFICATION_LINT_COMMAND", ("verification", "lint_command"), str),
    (
        "CHAWKIDAAR_VERIFICATION_TYPE_CHECK_COMMAND",
        ("verification", "type_check_command"),
        str,
    ),
    ("CHAWKIDAAR_TELEGRAM_ENABLED", ("telegram", "enabled"), bool),
    ("CHAWKIDAAR_TELEGRAM_BOT_TOKEN", ("telegram", "bot_token"), str),
    ("CHAWKIDAAR_TELEGRAM_CHAT_ID", ("telegram", "chat_id"), str),
]

SENSITIVE_KEYS = {("telegram", "bot_token"), ("telegram", "chat_id")}


class EnvConfigResolver:
    """Resolves environment variables and applies overrides to config dicts."""

    @classmethod
    def parse_bool(cls, env_name: str, val_str: str) -> bool:
        """Parse string to boolean or raise InvalidConfigFormatError."""
        v = val_str.strip().lower()
        if v in ("true", "1", "yes", "on"):
            return True
        if v in ("false", "0", "no", "off"):
            return False
        msg = (
            f"Invalid boolean environment variable '{env_name}': '{val_str}'. "
            "Expected 'true' or 'false'."
        )
        raise InvalidConfigFormatError(env_name, msg)

    @classmethod
    def parse_int(cls, env_name: str, val_str: str) -> int:
        """Parse string to integer or raise InvalidConfigFormatError."""
        try:
            return int(val_str.strip())
        except ValueError as err:
            msg = (
                f"Invalid integer environment variable '{env_name}': '{val_str}'. "
                "Expected an integer."
            )
            raise InvalidConfigFormatError(env_name, msg) from err

    @classmethod
    def apply_overrides(cls, data: Dict[str, Any]) -> Dict[str, Any]:
        """Read environment variables and apply explicit overrides to data dict.

        Raises:
            InvalidConfigFormatError: If an env variable fails type conversion.
        """
        updated_data = copy.deepcopy(data)

        for env_name, (section, field), expected_type in ENV_MAPPINGS:
            if env_name in os.environ:
                raw_val = os.environ[env_name]

                if expected_type is bool:
                    coerced_val: Any = cls.parse_bool(env_name, raw_val)
                elif expected_type is int:
                    coerced_val = cls.parse_int(env_name, raw_val)
                else:
                    coerced_val = raw_val

                if section not in updated_data or not isinstance(
                    updated_data[section], dict
                ):
                    updated_data[section] = {}

                updated_data[section][field] = coerced_val

        return updated_data


def redact_config_dict(data: Dict[str, Any]) -> Dict[str, Any]:
    """Return a deep copy of config data dictionary with sensitive fields redacted."""
    redacted = copy.deepcopy(data)
    for section, field in SENSITIVE_KEYS:
        if (
            section in redacted
            and isinstance(redacted[section], dict)
            and field in redacted[section]
        ):
            val = redacted[section][field]
            if val:
                redacted[section][field] = "***REDACTED***"
    return redacted

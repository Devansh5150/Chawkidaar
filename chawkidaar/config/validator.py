"""Semantic Configuration Validator for Chawkidaar.

Performs domain-specific and cross-field validation rules on ProjectConfig instances,
aggregating issues into a ConfigValidationError.
"""

from typing import List, Set

from chawkidaar.config.exceptions import ConfigValidationError
from chawkidaar.config.schema import ProjectConfig

KNOWN_EVENT_TYPES: Set[str] = {
    "LoopStarted",
    "VerificationStarted",
    "VerificationPassed",
    "VerificationFailed",
    "NotificationRequested",
    "WaitingForApproval",
    "LoopApproved",
    "LoopFailed",
    "LoopPaused",
    "StateChanged",
}


class ConfigValidator:
    """Validates cross-field relationships and semantic configuration constraints."""

    @classmethod
    def validate(cls, config: ProjectConfig) -> None:
        """Validate ProjectConfig for semantic correctness.

        Raises:
            ConfigValidationError: If one or more semantic validation rules fail.
        """
        errors: List[dict] = []

        # Cross-field rule: Telegram credentials required if enabled
        if config.telegram.enabled:
            if not config.telegram.bot_token.strip():
                errors.append({
                    "field": "telegram.bot_token",
                    "reason": "bot_token is required when Telegram is enabled.",
                })
            if not config.telegram.chat_id.strip():
                errors.append({
                    "field": "telegram.chat_id",
                    "reason": "chat_id is required when Telegram is enabled.",
                })

        if config.agent.agent_type == "custom" and not config.agent.command.strip():
            errors.append({
                "field": "agent.command",
                "reason": "command is required when agent_type is 'custom'.",
            })

        # Event name validation for notification_events
        allowed_events_str = ", ".join(sorted(list(KNOWN_EVENT_TYPES)))
        for event in config.telegram.notification_events:
            if event not in KNOWN_EVENT_TYPES:
                errors.append({
                    "field": "telegram.notification_events",
                    "reason": (
                        f"Unknown event '{event}'. Allowed: {allowed_events_str}"
                    ),
                })

        # Path semantic validation
        state_path = config.loop.state_file_path.strip()
        if not state_path.endswith(".json"):
            errors.append({
                "field": "loop.state_file_path",
                "reason": f"state_file_path '{state_path}' must end in '.json'.",
            })

        if errors:
            reasons = [f"[{err['field']}] {err['reason']}" for err in errors]
            summary = "; ".join(reasons)
            raise ConfigValidationError(reason=summary, errors=errors)


def validate_config(config: ProjectConfig) -> None:
    """Convenience function for semantic configuration validation."""
    ConfigValidator.validate(config)

"""Environment configuration loading, validation, and log secret redaction."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from dotenv import load_dotenv

VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
MAX_ALLOWED_PURGE_CAP = 5000
_TRUE_VALUES = frozenset({"true", "1", "yes", "on"})
_FALSE_VALUES = frozenset({"false", "0", "no", "off"})
_PLACEHOLDER_PREFIXES = ("replace_with_", "your_")


class ConfigError(ValueError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True, slots=True)
class Config:
    """Validated runtime configuration for DCPurge."""

    discord_token: str = field(repr=False)
    guild_id: int | None = None
    audit_log_channel_id: int | None = None
    max_purge_amount: int = 500
    confirm_threshold: int = 50
    enable_message_content_intent: bool = False
    log_level: str = "INFO"

    def __str__(self) -> str:
        return (
            f"Config(guild_id={self.guild_id!r}, "
            f"audit_log_channel_id={self.audit_log_channel_id!r}, "
            f"max_purge_amount={self.max_purge_amount!r}, "
            f"confirm_threshold={self.confirm_threshold!r}, "
            f"enable_message_content_intent={self.enable_message_content_intent!r}, "
            f"log_level={self.log_level!r})"
        )


class TokenRedactingFilter(logging.Filter):
    """Logging filter that masks the Discord bot token before log records are emitted."""

    _exc_formatter = logging.Formatter()

    def __init__(self, token: str) -> None:
        super().__init__()
        self._token = token

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._token:
            return True

        try:
            rendered = record.getMessage()
        except Exception:
            if isinstance(record.msg, str) and self._token in record.msg:
                record.msg = record.msg.replace(self._token, "[REDACTED]")
        else:
            if self._token in rendered:
                record.msg = rendered.replace(self._token, "[REDACTED]")
                record.args = ()

        if record.exc_info and not record.exc_text:
            record.exc_text = self._exc_formatter.formatException(record.exc_info)
        if record.exc_text and self._token in record.exc_text:
            record.exc_text = record.exc_text.replace(self._token, "[REDACTED]")

        return True


def _parse_optional_positive_int(raw_value: str | None, var_name: str) -> int | None:
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    try:
        parsed = int(cleaned)
    except ValueError as exc:
        raise ConfigError(f"{var_name} must be a positive integer.") from exc
    if parsed <= 0:
        raise ConfigError(f"{var_name} must be a positive integer.")
    return parsed


def _parse_int_in_range(
    raw_value: str | None,
    var_name: str,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    if raw_value is None or not raw_value.strip():
        parsed = default
    else:
        try:
            parsed = int(raw_value.strip())
        except ValueError as exc:
            raise ConfigError(f"{var_name} must be an integer between {minimum} and {maximum}.") from exc

    if parsed < minimum or parsed > maximum:
        raise ConfigError(f"{var_name} must be between {minimum} and {maximum}.")
    return parsed


def _parse_bool(raw_value: str | None, var_name: str, default: bool) -> bool:
    if raw_value is None or not raw_value.strip():
        return default
    normalized = raw_value.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ConfigError(f"{var_name} must be a boolean (true/false).")


def _validate_token(raw_token: str | None) -> str:
    if raw_token is None:
        raise ConfigError("DISCORD_TOKEN is required and cannot be empty.")
    token = raw_token.strip()
    if not token:
        raise ConfigError("DISCORD_TOKEN is required and cannot be empty.")
    lowered = token.lower()
    if lowered == "change_me" or lowered.startswith(_PLACEHOLDER_PREFIXES):
        raise ConfigError("DISCORD_TOKEN is still set to a placeholder value.")
    return token


def _validate_log_level(raw_level: str | None) -> str:
    if raw_level is None or not raw_level.strip():
        return "INFO"
    level = raw_level.strip().upper()
    if level not in VALID_LOG_LEVELS:
        allowed = ", ".join(sorted(VALID_LOG_LEVELS))
        raise ConfigError(f"LOG_LEVEL must be one of: {allowed}.")
    return level


def load_config(
    env: Mapping[str, str] | None = None,
    *,
    load_dotenv_file: bool = True,
) -> Config:
    """Load and validate DCPurge configuration from environment variables."""
    if env is None:
        if load_dotenv_file:
            load_dotenv()
        source: Mapping[str, str] = os.environ
    else:
        source = env

    discord_token = _validate_token(source.get("DISCORD_TOKEN"))
    guild_id = _parse_optional_positive_int(source.get("GUILD_ID"), "GUILD_ID")
    audit_log_channel_id = _parse_optional_positive_int(
        source.get("AUDIT_LOG_CHANNEL_ID"),
        "AUDIT_LOG_CHANNEL_ID",
    )
    max_purge_amount = _parse_int_in_range(
        source.get("MAX_PURGE_AMOUNT"),
        "MAX_PURGE_AMOUNT",
        default=500,
        minimum=1,
        maximum=MAX_ALLOWED_PURGE_CAP,
    )
    confirm_threshold = _parse_int_in_range(
        source.get("CONFIRM_THRESHOLD"),
        "CONFIRM_THRESHOLD",
        default=50,
        minimum=1,
        maximum=max_purge_amount,
    )
    enable_message_content_intent = _parse_bool(
        source.get("ENABLE_MESSAGE_CONTENT_INTENT"),
        "ENABLE_MESSAGE_CONTENT_INTENT",
        default=False,
    )
    log_level = _validate_log_level(source.get("LOG_LEVEL"))

    return Config(
        discord_token=discord_token,
        guild_id=guild_id,
        audit_log_channel_id=audit_log_channel_id,
        max_purge_amount=max_purge_amount,
        confirm_threshold=confirm_threshold,
        enable_message_content_intent=enable_message_content_intent,
        log_level=log_level,
    )

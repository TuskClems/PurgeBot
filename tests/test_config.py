"""Automated tests for environment configuration loading and validation."""

from __future__ import annotations

import pytest

from config import ConfigError, load_config


def test_load_config_minimal_defaults() -> None:
    cfg = load_config({"DISCORD_TOKEN": "test_token_abc123"}, load_dotenv_file=False)

    assert cfg.discord_token == "test_token_abc123"
    assert cfg.guild_id is None
    assert cfg.audit_log_channel_id is None
    assert cfg.max_purge_amount == 500
    assert cfg.confirm_threshold == 50
    assert cfg.enable_message_content_intent is False
    assert cfg.log_level == "INFO"


def test_load_config_all_overrides() -> None:
    cfg = load_config(
        {
            "DISCORD_TOKEN": "  secret-bot-token  ",
            "GUILD_ID": "123456789012345678",
            "AUDIT_LOG_CHANNEL_ID": "987654321098765432",
            "MAX_PURGE_AMOUNT": "250",
            "CONFIRM_THRESHOLD": "25",
            "ENABLE_MESSAGE_CONTENT_INTENT": "TRUE",
            "LOG_LEVEL": "debug",
        },
        load_dotenv_file=False,
    )

    assert cfg.discord_token == "secret-bot-token"
    assert cfg.guild_id == 123456789012345678
    assert cfg.audit_log_channel_id == 987654321098765432
    assert cfg.max_purge_amount == 250
    assert cfg.confirm_threshold == 25
    assert cfg.enable_message_content_intent is True
    assert cfg.log_level == "DEBUG"


@pytest.mark.parametrize(
    "token",
    [
        None,
        "",
        "   ",
        "replace_with_your_discord_bot_token",
        "your_token_here",
        "CHANGE_ME",
    ],
)
def test_load_config_rejects_missing_or_placeholder_token(token: str | None) -> None:
    env: dict[str, str] = {}
    if token is not None:
        env["DISCORD_TOKEN"] = token

    with pytest.raises(ConfigError) as exc_info:
        load_config(env, load_dotenv_file=False)

    if token and token.strip():
        assert token.strip() not in str(exc_info.value)


@pytest.mark.parametrize("var_name", ["GUILD_ID", "AUDIT_LOG_CHANNEL_ID"])
@pytest.mark.parametrize("bad_value", ["abc", "0", "-42"])
def test_load_config_rejects_invalid_optional_ids(var_name: str, bad_value: str) -> None:
    with pytest.raises(ConfigError):
        load_config(
            {"DISCORD_TOKEN": "valid-token", var_name: bad_value},
            load_dotenv_file=False,
        )


@pytest.mark.parametrize("bad_max", ["0", "-1", "5001", "not-an-int"])
def test_load_config_rejects_invalid_max_purge_amount(bad_max: str) -> None:
    with pytest.raises(ConfigError):
        load_config(
            {"DISCORD_TOKEN": "valid-token", "MAX_PURGE_AMOUNT": bad_max},
            load_dotenv_file=False,
        )


def test_load_config_rejects_confirm_threshold_above_max() -> None:
    with pytest.raises(ConfigError):
        load_config(
            {
                "DISCORD_TOKEN": "valid-token",
                "MAX_PURGE_AMOUNT": "100",
                "CONFIRM_THRESHOLD": "101",
            },
            load_dotenv_file=False,
        )


def test_load_config_rejects_invalid_bool_and_log_level() -> None:
    with pytest.raises(ConfigError):
        load_config(
            {"DISCORD_TOKEN": "valid-token", "ENABLE_MESSAGE_CONTENT_INTENT": "maybe"},
            load_dotenv_file=False,
        )

    with pytest.raises(ConfigError):
        load_config(
            {"DISCORD_TOKEN": "valid-token", "LOG_LEVEL": "VERBOSE"},
            load_dotenv_file=False,
        )


def test_config_repr_and_str_do_not_expose_token() -> None:
    secret = "super_secret_discord_token_value"
    cfg = load_config({"DISCORD_TOKEN": secret}, load_dotenv_file=False)

    assert secret not in repr(cfg)
    assert secret not in str(cfg)

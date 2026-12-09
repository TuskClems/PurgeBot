"""Automated tests for Stage 1 module imports, intents, bot bootstrap, and log redaction."""

from __future__ import annotations

import importlib
import logging

import pytest

from bot import DCPurgeBot, build_intents
from config import TokenRedactingFilter, load_config


@pytest.mark.parametrize(
    "module_name",
    [
        "bot",
        "config",
        "commands.purge",
        "services.purge_engine",
        "services.job_lock",
        "utils.permissions",
        "utils.audit_log",
    ],
)
def test_stage1_modules_import_cleanly(module_name: str) -> None:
    module = importlib.import_module(module_name)
    assert module is not None


def test_build_intents_respects_message_content_flag() -> None:
    intents_default = build_intents(False)
    assert intents_default.guilds is True
    assert intents_default.guild_messages is True
    assert intents_default.message_content is False

    intents_enabled = build_intents(True)
    assert intents_enabled.guilds is True
    assert intents_enabled.guild_messages is True
    assert intents_enabled.message_content is True


async def test_bot_initializes_and_loads_purge_cog_without_connecting() -> None:
    cfg = load_config({"DISCORD_TOKEN": "unit-test-token"}, load_dotenv_file=False)
    bot = DCPurgeBot(cfg)
    try:
        await bot.load_extension("commands.purge")
        assert bot.get_cog("PurgeCog") is not None
        assert bot.tree.get_command("purge") is not None
    finally:
        await bot.close()


def test_token_redacting_filter_masks_direct_and_formatted_logs() -> None:
    secret = "secret-token-xyz"
    log_filter = TokenRedactingFilter(secret)

    direct_record = logging.LogRecord(
        name="dcpurge",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg=f"Failed login with {secret}",
        args=(),
        exc_info=None,
    )
    assert log_filter.filter(direct_record) is True
    assert secret not in direct_record.getMessage()
    assert "[REDACTED]" in direct_record.getMessage()

    formatted_record = logging.LogRecord(
        name="dcpurge",
        level=logging.INFO,
        pathname=__file__,
        lineno=2,
        msg="Token leaked in arg: %s (code %d)",
        args=(secret, 401),
        exc_info=None,
    )
    assert log_filter.filter(formatted_record) is True
    rendered = formatted_record.getMessage()
    assert secret not in rendered
    assert "Token leaked in arg: [REDACTED] (code 401)" == rendered

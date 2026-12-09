"""Tests for the /purge slash command cog and safety guards."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from commands.purge import PurgeCog, format_purge_summary, requires_confirmation
from config import load_config
from services.job_lock import ChannelJobLock
from services.purge_engine import PurgeCriteria, PurgeStats


def _make_interaction(
    *,
    user_id: int = 10,
    channel_id: int = 20,
    guild_id: int = 30,
    user_manage: bool = True,
    bot_manage: bool = True,
) -> SimpleNamespace:
    def permissions_for(member: SimpleNamespace) -> SimpleNamespace:
        if member.id == user_id:
            return SimpleNamespace(
                view_channel=True,
                read_message_history=True,
                manage_messages=user_manage,
            )
        return SimpleNamespace(
            view_channel=True,
            read_message_history=True,
            manage_messages=bot_manage,
        )

    async def history(limit: int = 100):
        if False:
            yield None

    async def delete_messages(messages, reason=None):
        return None

    channel = SimpleNamespace(
        id=channel_id,
        permissions_for=permissions_for,
        history=history,
        delete_messages=delete_messages,
    )
    bot_member = SimpleNamespace(id=999)
    guild = SimpleNamespace(id=guild_id, me=bot_member, get_member=lambda _: bot_member)
    response = SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock())
    return SimpleNamespace(
        user=SimpleNamespace(id=user_id),
        guild=guild,
        channel=channel,
        response=response,
        edit_original_response=AsyncMock(),
    )


def test_requires_confirmation_and_summary_formatting() -> None:
    assert requires_confirmation(PurgeCriteria(amount=10), 50) is False
    assert requires_confirmation(PurgeCriteria(amount=50), 50) is True
    assert requires_confirmation(PurgeCriteria(amount=5, include_old=True), 50) is True
    assert requires_confirmation(PurgeCriteria(amount=5, skip_pinned=False), 50) is True

    text = format_purge_summary(
        PurgeStats(scanned=12, matched=10, deleted=9, skipped_pinned=1, skipped_too_old=1, failed=1),
        PurgeCriteria(amount=10, message_type="bots"),
    )
    assert "Deleted: **9**" in text
    assert "Skipped (pinned): **1**" in text
    assert "Skipped (≥14 days old): **1**" in text
    assert "Failed: **1**" in text


async def test_purge_command_enforces_max_amount_and_intent_guard() -> None:
    cfg = load_config(
        {"DISCORD_TOKEN": "unit-test-token", "MAX_PURGE_AMOUNT": "100", "CONFIRM_THRESHOLD": "50"},
        load_dotenv_file=False,
    )
    bot = SimpleNamespace(config=cfg, user=SimpleNamespace(id=999), get_channel=lambda _: None)
    cog = PurgeCog(bot)

    interaction_over = _make_interaction()
    await cog.purge.callback(cog, interaction_over, amount=101)
    interaction_over.response.send_message.assert_awaited_once()
    assert "exceeds the configured limit" in interaction_over.response.send_message.call_args.args[0]

    interaction_kw = _make_interaction()
    await cog.purge.callback(cog, interaction_kw, amount=10, keyword="spam")
    interaction_kw.response.send_message.assert_awaited_once()
    assert "ENABLE_MESSAGE_CONTENT_INTENT=true" in interaction_kw.response.send_message.call_args.args[0]


async def test_purge_command_enforces_permissions_and_channel_lock() -> None:
    cfg = load_config({"DISCORD_TOKEN": "unit-test-token"}, load_dotenv_file=False)
    job_lock = ChannelJobLock()
    bot = SimpleNamespace(config=cfg, user=SimpleNamespace(id=999), get_channel=lambda _: None)
    cog = PurgeCog(bot, job_lock=job_lock)

    interaction_denied = _make_interaction(user_manage=False)
    await cog.purge.callback(cog, interaction_denied, amount=5)
    assert "Manage Messages" in interaction_denied.response.send_message.call_args.args[0]

    async with job_lock.acquire(20):
        interaction_busy = _make_interaction(channel_id=20)
        await cog.purge.callback(cog, interaction_busy, amount=5)
        assert "already running" in interaction_busy.response.send_message.call_args.args[0]


async def test_purge_command_executes_and_reports_summary() -> None:
    cfg = load_config({"DISCORD_TOKEN": "unit-test-token"}, load_dotenv_file=False)
    fake_engine = SimpleNamespace(
        execute=AsyncMock(return_value=PurgeStats(scanned=5, matched=4, deleted=4, skipped_pinned=1))
    )
    bot = SimpleNamespace(config=cfg, user=SimpleNamespace(id=999), get_channel=lambda _: None)
    cog = PurgeCog(bot, engine=fake_engine)  # type: ignore[arg-type]

    interaction = _make_interaction()
    await cog.purge.callback(cog, interaction, amount=10)

    interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
    fake_engine.execute.assert_awaited_once()
    final_msg = interaction.edit_original_response.call_args_list[-1].kwargs["content"]
    assert "Purge complete." in final_msg
    assert "Deleted: **4**" in final_msg

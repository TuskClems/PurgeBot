"""Tests for optional moderation audit logging."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from utils.audit_log import AuditLogRecord, build_audit_embed, send_audit_log


def _sample_record(*, cancelled: bool = False, failed: int = 0) -> AuditLogRecord:
    return AuditLogRecord(
        guild_id=111,
        channel_id=222,
        moderator_id=333,
        deleted=25,
        skipped_pinned=2,
        skipped_too_old=3,
        failed=failed,
        cancelled=cancelled,
        requested_amount=30,
        filters_summary="type=bots",
    )


def test_build_audit_embed_colors_and_fields() -> None:
    ok_embed = build_audit_embed(_sample_record())
    assert ok_embed.color == discord.Color.green()
    assert "Completed" in (ok_embed.title or "")

    cancelled_embed = build_audit_embed(_sample_record(cancelled=True))
    assert cancelled_embed.color == discord.Color.orange()
    assert "Cancelled" in (cancelled_embed.title or "")


async def test_send_audit_log_skips_when_unconfigured() -> None:
    bot = SimpleNamespace(get_channel=lambda _: None)
    assert await send_audit_log(bot, None, _sample_record()) is False


async def test_send_audit_log_sends_embed_and_handles_missing_channel() -> None:
    send_mock = AsyncMock()
    channel = SimpleNamespace(send=send_mock)
    bot = SimpleNamespace(get_channel=lambda cid: channel if cid == 999 else None)

    assert await send_audit_log(bot, 999, _sample_record()) is True
    send_mock.assert_awaited_once()

    forbidden_resp = SimpleNamespace(status=403, reason="Forbidden")
    bot_fail = SimpleNamespace(
        get_channel=lambda _: None,
        fetch_channel=AsyncMock(side_effect=discord.Forbidden(forbidden_resp, "missing access")),
    )
    assert await send_audit_log(bot_fail, 888, _sample_record()) is False

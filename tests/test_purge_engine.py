"""Tests for PurgeEngine filtering, 14-day cutoff, batching, error handling, and cancellation."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord
import pytest

from services.purge_engine import (
    BULK_DELETE_MAX_AGE,
    PurgeCriteria,
    PurgeEngine,
    is_bulk_deletable,
    message_matches_filters,
)

NOW = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)


def _http_exc(cls: type[discord.HTTPException], status: int, code: int = 0, message: str = "err") -> discord.HTTPException:
    resp = SimpleNamespace(status=status, reason=message)
    exc = cls(resp, {"code": code, "message": message})
    return exc


class FakeMessage:
    def __init__(
        self,
        msg_id: int,
        *,
        author_id: int = 1,
        is_bot: bool = False,
        content: str = "hello",
        pinned: bool = False,
        age: timedelta = timedelta(hours=1),
        attachments: list[object] | None = None,
        embeds: list[object] | None = None,
        delete_side_effect: Exception | None = None,
    ) -> None:
        self.id = msg_id
        self.author = SimpleNamespace(id=author_id, bot=is_bot)
        self.content = content
        self.pinned = pinned
        self.created_at = NOW - age
        self.attachments = attachments or []
        self.embeds = embeds or []
        self._delete_side_effect = delete_side_effect
        self.deleted = False

    async def delete(self) -> None:
        if self._delete_side_effect is not None:
            raise self._delete_side_effect
        self.deleted = True


class FakeChannel:
    def __init__(
        self,
        messages: list[FakeMessage],
        *,
        bulk_side_effects: list[Exception | None] | None = None,
    ) -> None:
        self.messages = messages
        self.bulk_calls: list[list[int]] = []
        self._bulk_side_effects = list(bulk_side_effects or [])

    async def history(self, limit: int = 100):
        for msg in self.messages[:limit]:
            yield msg

    async def delete_messages(self, messages: list[FakeMessage], reason: str | None = None) -> None:
        self.bulk_calls.append([m.id for m in messages])
        if self._bulk_side_effects:
            effect = self._bulk_side_effects.pop(0)
            if effect is not None:
                raise effect
        for msg in messages:
            msg.deleted = True


async def _noop_sleep(_: float) -> None:
    return None


def test_is_bulk_deletable_boundary() -> None:
    recent = FakeMessage(1, age=BULK_DELETE_MAX_AGE - timedelta(seconds=1))
    too_old = FakeMessage(2, age=BULK_DELETE_MAX_AGE + timedelta(seconds=1))
    assert is_bulk_deletable(recent, NOW) is True
    assert is_bulk_deletable(too_old, NOW) is False


def test_message_matches_filters_variants() -> None:
    bot_msg = FakeMessage(1, author_id=10, is_bot=True, content="Check https://example.com", embeds=[object()])
    human_msg = FakeMessage(2, author_id=20, is_bot=False, content="Alert keyword here", attachments=[object()])

    assert message_matches_filters(bot_msg, PurgeCriteria(amount=5, user_id=10)) is True
    assert message_matches_filters(human_msg, PurgeCriteria(amount=5, user_id=10)) is False

    assert message_matches_filters(human_msg, PurgeCriteria(amount=5, keyword="KEYWORD")) is True
    assert message_matches_filters(bot_msg, PurgeCriteria(amount=5, keyword="KEYWORD")) is False

    assert message_matches_filters(bot_msg, PurgeCriteria(amount=5, message_type="bots")) is True
    assert message_matches_filters(human_msg, PurgeCriteria(amount=5, message_type="bots")) is False
    assert message_matches_filters(human_msg, PurgeCriteria(amount=5, message_type="humans")) is True
    assert message_matches_filters(human_msg, PurgeCriteria(amount=5, message_type="attachments")) is True
    assert message_matches_filters(bot_msg, PurgeCriteria(amount=5, message_type="embeds")) is True
    assert message_matches_filters(bot_msg, PurgeCriteria(amount=5, message_type="links")) is True
    assert message_matches_filters(human_msg, PurgeCriteria(amount=5, message_type="links")) is False


async def test_purge_engine_skips_pinned_and_old_by_default_and_chunks_100() -> None:
    msgs = [FakeMessage(i) for i in range(1, 151)]
    msgs.insert(0, FakeMessage(900, pinned=True))
    msgs.append(FakeMessage(901, age=timedelta(days=15)))
    msgs.append(FakeMessage(902, age=timedelta(days=16)))

    channel = FakeChannel(msgs)
    engine = PurgeEngine(now_fn=lambda: NOW, sleep_fn=_noop_sleep)

    stats = await engine.execute(channel, PurgeCriteria(amount=152))

    assert stats.deleted == 150
    assert stats.skipped_pinned == 1
    assert stats.skipped_too_old == 2
    assert stats.failed == 0
    assert len(channel.bulk_calls) == 2
    assert len(channel.bulk_calls[0]) == 100
    assert len(channel.bulk_calls[1]) == 50


async def test_purge_engine_deletes_old_messages_only_when_include_old_enabled() -> None:
    recent = FakeMessage(1, age=timedelta(hours=2))
    old1 = FakeMessage(2, age=timedelta(days=20))
    old2 = FakeMessage(3, age=timedelta(days=25))
    channel = FakeChannel([recent, old1, old2])
    engine = PurgeEngine(now_fn=lambda: NOW, sleep_fn=_noop_sleep)

    stats = await engine.execute(channel, PurgeCriteria(amount=10, include_old=True))

    assert stats.deleted == 3
    assert stats.skipped_too_old == 0
    assert recent.deleted and old1.deleted and old2.deleted
    assert channel.bulk_calls == []  # 1 recent message uses single delete


async def test_purge_engine_handles_not_found_forbidden_and_rate_limit_retry() -> None:
    rate_limited_exc = _http_exc(discord.HTTPException, 429, 0, "rate limited")
    rate_limited_exc.retry_after = 0.01  # type: ignore[attr-defined]

    m1 = FakeMessage(1)
    m2 = FakeMessage(2, delete_side_effect=_http_exc(discord.NotFound, 404, 10008, "Unknown Message"))
    m3 = FakeMessage(3, delete_side_effect=_http_exc(discord.Forbidden, 403, 50013, "Missing Permissions"))
    m4 = FakeMessage(4)

    channel = FakeChannel(
        [m1, m2, m3, m4],
        bulk_side_effects=[rate_limited_exc, _http_exc(discord.HTTPException, 500, 0, "server error")],
    )
    engine = PurgeEngine(now_fn=lambda: NOW, sleep_fn=_noop_sleep)

    stats = await engine.execute(channel, PurgeCriteria(amount=10))

    assert stats.deleted == 1  # m1 deleted on fallback; m2 NotFound ignored; m3 Forbidden aborts
    assert stats.failed == 1
    assert stats.error_reason is not None
    assert m4.deleted is False


async def test_purge_engine_respects_cancellation() -> None:
    msgs = [FakeMessage(i) for i in range(1, 10)]
    channel = FakeChannel(msgs)
    engine = PurgeEngine(now_fn=lambda: NOW, sleep_fn=_noop_sleep)
    cancel_event = asyncio.Event()
    cancel_event.set()

    stats = await engine.execute(channel, PurgeCriteria(amount=10), cancel_event=cancel_event)

    assert stats.cancelled is True
    assert stats.deleted == 0


async def test_purge_engine_validates_inputs() -> None:
    channel = FakeChannel([])
    engine = PurgeEngine(now_fn=lambda: NOW, sleep_fn=_noop_sleep)

    with pytest.raises(ValueError):
        await engine.execute(channel, PurgeCriteria(amount=0))
    with pytest.raises(ValueError):
        await engine.execute(channel, PurgeCriteria(amount=5, message_type="invalid"))

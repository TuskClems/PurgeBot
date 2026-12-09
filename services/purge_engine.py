"""Message filtering and deletion engine for DCPurge."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import discord

LOGGER = logging.getLogger("dcpurge.engine")

BULK_DELETE_MAX_AGE = timedelta(days=14) - timedelta(minutes=1)
BULK_DELETE_BATCH_SIZE = 100
DEFAULT_MAX_SCAN_CAP = 5000
VALID_MESSAGE_TYPES = frozenset({"bots", "humans", "attachments", "links", "embeds"})
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class PurgeCriteria:
    """Criteria controlling which messages are eligible for deletion."""

    amount: int
    user_id: int | None = None
    keyword: str | None = None
    message_type: str | None = None
    skip_pinned: bool = True
    include_old: bool = False
    max_scan: int | None = None

    def describe_filters(self) -> str:
        """Return a concise human-readable description of active filters."""
        parts: list[str] = []
        if self.user_id is not None:
            parts.append(f"user={self.user_id}")
        if self.keyword:
            parts.append(f"keyword={self.keyword!r}")
        if self.message_type:
            parts.append(f"type={self.message_type}")
        if not self.skip_pinned:
            parts.append("include_pinned=True")
        if self.include_old:
            parts.append("include_old=True")
        return ", ".join(parts) if parts else "none"


@dataclass(slots=True)
class PurgeStats:
    """Counters summarizing the outcome of a purge operation."""

    scanned: int = 0
    matched: int = 0
    deleted: int = 0
    skipped_pinned: int = 0
    skipped_too_old: int = 0
    failed: int = 0
    cancelled: bool = False
    error_reason: str | None = None


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_bulk_deletable(message: Any, now: datetime) -> bool:
    """Return True if the message is safely within Discord's 14-day bulk delete window."""
    created_at = getattr(message, "created_at", None)
    if created_at is None:
        return False
    return (_normalize_utc(now) - _normalize_utc(created_at)) < BULK_DELETE_MAX_AGE


def message_matches_filters(message: Any, criteria: PurgeCriteria) -> bool:
    """Evaluate optional user, keyword, and message-type filters on a message."""
    if criteria.user_id is not None:
        author = getattr(message, "author", None)
        if getattr(author, "id", None) != criteria.user_id:
            return False

    if criteria.keyword:
        content = getattr(message, "content", None) or ""
        if criteria.keyword.lower() not in content.lower():
            return False

    if criteria.message_type is not None:
        author = getattr(message, "author", None)
        is_bot = bool(getattr(author, "bot", False))
        if criteria.message_type == "bots" and not is_bot:
            return False
        if criteria.message_type == "humans" and is_bot:
            return False
        if criteria.message_type == "attachments" and not getattr(message, "attachments", None):
            return False
        if criteria.message_type == "embeds" and not getattr(message, "embeds", None):
            return False
        if criteria.message_type == "links":
            content = getattr(message, "content", None) or ""
            if not _URL_RE.search(content):
                return False

    return True


def _is_cancelled(cancel_event: asyncio.Event | None) -> bool:
    return cancel_event is not None and cancel_event.is_set()


class PurgeEngine:
    """Executes safe, bounded message purges in a Discord channel."""

    def __init__(
        self,
        *,
        now_fn: Callable[[], datetime] | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        single_delete_delay: float = 0.35,
        max_retries: int = 3,
    ) -> None:
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._sleep = sleep_fn
        self._single_delete_delay = single_delete_delay
        self._max_retries = max_retries

    async def execute(
        self,
        channel: Any,
        criteria: PurgeCriteria,
        cancel_event: asyncio.Event | None = None,
    ) -> PurgeStats:
        """Scan channel history, filter eligible messages, and delete them safely."""
        if criteria.amount < 1:
            raise ValueError("Purge amount must be at least 1.")
        if criteria.message_type is not None and criteria.message_type not in VALID_MESSAGE_TYPES:
            raise ValueError(f"Unsupported message_type: {criteria.message_type!r}")

        stats = PurgeStats()
        now = _normalize_utc(self._now_fn())
        scan_limit = criteria.max_scan or min(max(criteria.amount * 10, 200), DEFAULT_MAX_SCAN_CAP)

        bulk_candidates: list[Any] = []
        old_candidates: list[Any] = []

        try:
            async for msg in channel.history(limit=scan_limit):
                if _is_cancelled(cancel_event):
                    stats.cancelled = True
                    break

                stats.scanned += 1

                if criteria.skip_pinned and getattr(msg, "pinned", False):
                    stats.skipped_pinned += 1
                    continue

                if not message_matches_filters(msg, criteria):
                    continue

                if is_bulk_deletable(msg, now):
                    bulk_candidates.append(msg)
                    stats.matched += 1
                elif criteria.include_old:
                    old_candidates.append(msg)
                    stats.matched += 1
                else:
                    stats.skipped_too_old += 1
                    if stats.matched + stats.skipped_too_old >= criteria.amount:
                        break

                if stats.matched >= criteria.amount:
                    break
        except discord.Forbidden:
            stats.error_reason = "Bot lacks permission to read message history in this channel."
            return stats
        except discord.HTTPException as exc:
            stats.error_reason = f"Failed while reading channel history (HTTP {exc.status})."
            return stats

        if stats.cancelled:
            return stats

        # Phase 1: Bulk delete messages younger than 14 days in batches of 100.
        aborted = False
        for start in range(0, len(bulk_candidates), BULK_DELETE_BATCH_SIZE):
            if _is_cancelled(cancel_event):
                stats.cancelled = True
                break

            chunk = bulk_candidates[start : start + BULK_DELETE_BATCH_SIZE]
            if len(chunk) == 1:
                if not await self._delete_single(chunk[0], stats, cancel_event):
                    aborted = True
                    break
                continue

            aborted = not await self._delete_bulk_chunk(channel, chunk, criteria, stats, cancel_event)
            if aborted or stats.cancelled:
                break

        # Phase 2: Single-delete messages >= 14 days old when explicitly enabled.
        if criteria.include_old and not aborted and not stats.cancelled:
            for idx, msg in enumerate(old_candidates):
                if _is_cancelled(cancel_event):
                    stats.cancelled = True
                    break
                if not await self._delete_single(msg, stats, cancel_event):
                    break
                if idx + 1 < len(old_candidates) and not _is_cancelled(cancel_event):
                    await self._sleep(self._single_delete_delay)

        return stats

    async def _delete_bulk_chunk(
        self,
        channel: Any,
        chunk: list[Any],
        criteria: PurgeCriteria,
        stats: PurgeStats,
        cancel_event: asyncio.Event | None,
    ) -> bool:
        for attempt in range(self._max_retries + 1):
            if _is_cancelled(cancel_event):
                stats.cancelled = True
                return False
            try:
                await channel.delete_messages(chunk, reason="DCPurge bulk deletion")
                stats.deleted += len(chunk)
                return True
            except discord.Forbidden:
                stats.failed += len(chunk)
                stats.error_reason = "Bot lost permission to delete messages in this channel."
                return False
            except discord.HTTPException as exc:
                if exc.status == 429 and attempt < self._max_retries:
                    retry_after = float(getattr(exc, "retry_after", 1.0) or 1.0)
                    LOGGER.warning("Bulk delete rate-limited; retrying in %.2fs.", retry_after)
                    await self._sleep(retry_after)
                    continue

                if exc.code == 50034:
                    # One or more messages crossed the 14-day threshold mid-run.
                    if not criteria.include_old:
                        now = _normalize_utc(self._now_fn())
                        for msg in chunk:
                            if is_bulk_deletable(msg, now):
                                if not await self._delete_single(msg, stats, cancel_event):
                                    return False
                            else:
                                stats.skipped_too_old += 1
                        return True

                LOGGER.warning(
                    "Bulk delete failed (status=%s, code=%s); falling back to single deletes.",
                    exc.status,
                    exc.code,
                )
                for msg in chunk:
                    if _is_cancelled(cancel_event):
                        stats.cancelled = True
                        return False
                    if not await self._delete_single(msg, stats, cancel_event):
                        return False
                return True

        stats.failed += len(chunk)
        return True

    async def _delete_single(
        self,
        msg: Any,
        stats: PurgeStats,
        cancel_event: asyncio.Event | None,
    ) -> bool:
        for attempt in range(self._max_retries + 1):
            if _is_cancelled(cancel_event):
                stats.cancelled = True
                return False
            try:
                await msg.delete()
                stats.deleted += 1
                return True
            except discord.NotFound:
                # Message was already deleted concurrently; do not count as failed.
                return True
            except discord.Forbidden:
                stats.failed += 1
                stats.error_reason = "Bot lost permission to delete messages in this channel."
                return False
            except discord.HTTPException as exc:
                if exc.status == 429 and attempt < self._max_retries:
                    retry_after = float(getattr(exc, "retry_after", 1.0) or 1.0)
                    LOGGER.warning("Single delete rate-limited; retrying in %.2fs.", retry_after)
                    await self._sleep(retry_after)
                    continue
                LOGGER.warning(
                    "Failed to delete message %s (status=%s, code=%s).",
                    getattr(msg, "id", "unknown"),
                    exc.status,
                    exc.code,
                )
                stats.failed += 1
                return True

        stats.failed += 1
        return True

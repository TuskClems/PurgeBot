"""Per-channel job locking and cancellation registry for DCPurge."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class ChannelBusyError(RuntimeError):
    """Raised when a purge operation is already running in the target channel."""


class ChannelJobLock:
    """In-memory per-channel lock and cancellation registry."""

    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}
        self._cancel_events: dict[int, asyncio.Event] = {}

    def is_locked(self, channel_id: int) -> bool:
        """Return True if a purge is currently active in the given channel."""
        lock = self._locks.get(channel_id)
        return lock.locked() if lock is not None else False

    def active_channels(self) -> frozenset[int]:
        """Return the set of channel IDs currently running a purge."""
        return frozenset(cid for cid, lock in self._locks.items() if lock.locked())

    def request_cancel(self, channel_id: int) -> bool:
        """Signal the active purge in the given channel to stop gracefully."""
        event = self._cancel_events.get(channel_id)
        if event is None:
            return False
        event.set()
        return True

    def cancel_all(self) -> int:
        """Signal all active channel purges to stop and return how many were signalled."""
        count = 0
        for event in self._cancel_events.values():
            if not event.is_set():
                event.set()
                count += 1
        return count

    @asynccontextmanager
    async def acquire(self, channel_id: int) -> AsyncIterator[asyncio.Event]:
        """Acquire exclusive purge access for a channel and yield its cancel event."""
        lock = self._locks.setdefault(channel_id, asyncio.Lock())
        if lock.locked():
            raise ChannelBusyError(f"A purge job is already active in channel {channel_id}.")
        await lock.acquire()
        cancel_event = asyncio.Event()
        self._cancel_events[channel_id] = cancel_event
        try:
            yield cancel_event
        finally:
            self._cancel_events.pop(channel_id, None)
            lock.release()
            if not lock.locked():
                self._locks.pop(channel_id, None)

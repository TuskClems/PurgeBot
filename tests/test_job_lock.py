"""Tests for per-channel purge locking and cancellation tracking."""

from __future__ import annotations

import pytest

from services.job_lock import ChannelBusyError, ChannelJobLock


async def test_channel_job_lock_prevents_concurrent_same_channel_but_allows_other_channels() -> None:
    registry = ChannelJobLock()
    assert registry.is_locked(100) is False

    async with registry.acquire(100) as cancel_100:
        assert registry.is_locked(100) is True
        assert registry.active_channels() == frozenset({100})
        assert cancel_100.is_set() is False

        with pytest.raises(ChannelBusyError):
            async with registry.acquire(100):
                pass

        async with registry.acquire(200) as cancel_200:
            assert registry.active_channels() == frozenset({100, 200})
            assert cancel_200.is_set() is False

        assert registry.is_locked(200) is False

    assert registry.is_locked(100) is False
    assert registry.active_channels() == frozenset()


async def test_channel_job_lock_request_cancel_and_cancel_all() -> None:
    registry = ChannelJobLock()
    assert registry.request_cancel(123) is False

    async with registry.acquire(10) as ev10:
        async with registry.acquire(20) as ev20:
            assert registry.request_cancel(10) is True
            assert ev10.is_set() is True
            assert ev20.is_set() is False

            signalled = registry.cancel_all()
            assert signalled == 1
            assert ev20.is_set() is True

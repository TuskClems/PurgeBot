"""Tests for moderator and bot channel permission validation."""

from __future__ import annotations

from types import SimpleNamespace

from utils.permissions import REQUIRED_PERMISSIONS, check_purge_permissions


def _make_perms(**overrides: bool) -> SimpleNamespace:
    data = {perm: True for perm in REQUIRED_PERMISSIONS}
    data.update(overrides)
    return SimpleNamespace(**data)


def _make_channel(user_perms: SimpleNamespace, bot_perms: SimpleNamespace) -> SimpleNamespace:
    def permissions_for(member: SimpleNamespace) -> SimpleNamespace:
        return user_perms if member.id == 1 else bot_perms

    async def history(limit: int = 100):
        if False:
            yield None

    async def delete_messages(messages, reason: str | None = None):
        return None

    return SimpleNamespace(
        permissions_for=permissions_for,
        history=history,
        delete_messages=delete_messages,
    )


def test_check_purge_permissions_allows_when_all_present() -> None:
    channel = _make_channel(_make_perms(), _make_perms())
    result = check_purge_permissions(SimpleNamespace(id=1), SimpleNamespace(id=2), channel)

    assert result.allowed is True
    assert result.missing_user_permissions == ()
    assert result.missing_bot_permissions == ()
    assert result.reason is None


def test_check_purge_permissions_reports_missing_user_and_bot_perms() -> None:
    channel = _make_channel(
        _make_perms(manage_messages=False),
        _make_perms(read_message_history=False, manage_messages=False),
    )
    result = check_purge_permissions(SimpleNamespace(id=1), SimpleNamespace(id=2), channel)

    assert result.allowed is False
    assert result.missing_user_permissions == ("manage_messages",)
    assert result.missing_bot_permissions == ("read_message_history", "manage_messages")
    assert "You are missing: Manage Messages." in (result.reason or "")
    assert "Bot is missing: Read Message History, Manage Messages." in (result.reason or "")


def test_check_purge_permissions_rejects_unsupported_channel_or_missing_members() -> None:
    dm_like = SimpleNamespace(id=99)
    res_channel = check_purge_permissions(SimpleNamespace(id=1), SimpleNamespace(id=2), dm_like)
    assert res_channel.allowed is False

    res_none = check_purge_permissions(SimpleNamespace(id=1), SimpleNamespace(id=2), None)
    assert res_none.allowed is False

    valid_channel = _make_channel(_make_perms(), _make_perms())
    assert check_purge_permissions(None, SimpleNamespace(id=2), valid_channel).allowed is False
    assert check_purge_permissions(SimpleNamespace(id=1), None, valid_channel).allowed is False

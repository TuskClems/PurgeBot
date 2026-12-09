"""Permission validation helpers for DCPurge."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

REQUIRED_PERMISSIONS: tuple[str, ...] = (
    "view_channel",
    "read_message_history",
    "manage_messages",
)

_PERMISSION_LABELS: dict[str, str] = {
    "view_channel": "View Channel",
    "read_message_history": "Read Message History",
    "manage_messages": "Manage Messages",
}


@dataclass(frozen=True, slots=True)
class PermissionCheckResult:
    """Outcome of verifying moderator and bot permissions for a channel."""

    allowed: bool
    missing_user_permissions: tuple[str, ...] = ()
    missing_bot_permissions: tuple[str, ...] = ()
    reason: str | None = None


def _format_missing(perms: tuple[str, ...]) -> str:
    return ", ".join(_PERMISSION_LABELS.get(perm, perm) for perm in perms)


def check_purge_permissions(
    member: Any,
    bot_member: Any,
    channel: Any,
) -> PermissionCheckResult:
    """Verify invoker and bot channel permissions for safely purging messages."""
    if channel is None:
        return PermissionCheckResult(
            allowed=False,
            reason="This command can only be used inside a server text channel or thread.",
        )

    if (
        not hasattr(channel, "permissions_for")
        or not hasattr(channel, "history")
        or not hasattr(channel, "delete_messages")
    ):
        return PermissionCheckResult(
            allowed=False,
            reason="Purge is only supported in server text channels and threads.",
        )

    if member is None:
        return PermissionCheckResult(
            allowed=False,
            reason="Could not resolve your server member permissions.",
        )

    if bot_member is None:
        return PermissionCheckResult(
            allowed=False,
            reason="Could not resolve the bot's server permissions.",
        )

    user_perms = channel.permissions_for(member)
    bot_perms = channel.permissions_for(bot_member)

    missing_user = tuple(
        perm for perm in REQUIRED_PERMISSIONS if not getattr(user_perms, perm, False)
    )
    missing_bot = tuple(
        perm for perm in REQUIRED_PERMISSIONS if not getattr(bot_perms, perm, False)
    )

    if missing_user or missing_bot:
        parts: list[str] = []
        if missing_user:
            parts.append(f"You are missing: {_format_missing(missing_user)}.")
        if missing_bot:
            parts.append(f"Bot is missing: {_format_missing(missing_bot)}.")
        return PermissionCheckResult(
            allowed=False,
            missing_user_permissions=missing_user,
            missing_bot_permissions=missing_bot,
            reason=" ".join(parts),
        )

    return PermissionCheckResult(allowed=True)

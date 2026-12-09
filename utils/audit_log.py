"""Optional moderation audit log embed builder and sender."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import discord

LOGGER = logging.getLogger("dcpurge.audit")


@dataclass(frozen=True, slots=True)
class AuditLogRecord:
    """Structured summary of a completed or cancelled purge job."""

    guild_id: int
    channel_id: int
    moderator_id: int
    deleted: int
    skipped_pinned: int
    skipped_too_old: int
    failed: int
    cancelled: bool
    requested_amount: int = 0
    filters_summary: str = "none"


def build_audit_embed(record: AuditLogRecord) -> discord.Embed:
    """Build a Discord embed summarizing a purge execution."""
    has_issues = record.cancelled or record.failed > 0
    color = discord.Color.orange() if has_issues else discord.Color.green()
    status_label = "Cancelled" if record.cancelled else ("Completed with Errors" if record.failed > 0 else "Completed")

    embed = discord.Embed(
        title=f"DCPurge Summary — {status_label}",
        color=color,
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(name="Moderator", value=f"<@{record.moderator_id}> (`{record.moderator_id}`)", inline=True)
    embed.add_field(name="Channel", value=f"<#{record.channel_id}> (`{record.channel_id}`)", inline=True)
    embed.add_field(name="Requested", value=str(record.requested_amount), inline=True)
    embed.add_field(name="Deleted", value=str(record.deleted), inline=True)
    embed.add_field(name="Skipped (Pinned)", value=str(record.skipped_pinned), inline=True)
    embed.add_field(name="Skipped (≥14d)", value=str(record.skipped_too_old), inline=True)
    embed.add_field(name="Failed", value=str(record.failed), inline=True)
    embed.add_field(name="Filters", value=record.filters_summary or "none", inline=False)
    embed.set_footer(text=f"Guild ID: {record.guild_id}")
    return embed


async def send_audit_log(
    bot: Any,
    audit_channel_id: int | None,
    record: AuditLogRecord,
) -> bool:
    """Post an audit summary embed if an audit channel is configured."""
    if audit_channel_id is None:
        return False

    channel = bot.get_channel(audit_channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(audit_channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            LOGGER.warning("Unable to fetch audit log channel %s: %s", audit_channel_id, exc)
            return False

    embed = build_audit_embed(record)
    try:
        await channel.send(embed=embed)
        return True
    except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
        LOGGER.warning("Unable to post audit log to channel %s: %s", audit_channel_id, exc)
        return False

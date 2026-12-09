"""Slash command /purge with validation, confirmation UI, locking, and audit logging."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Literal

import discord
from discord import app_commands
from discord.ext import commands

from services.job_lock import ChannelBusyError, ChannelJobLock
from services.purge_engine import PurgeCriteria, PurgeEngine, PurgeStats
from utils.audit_log import AuditLogRecord, send_audit_log
from utils.permissions import check_purge_permissions

LOGGER = logging.getLogger("dcpurge.command")

MessageTypeChoice = Literal["bots", "humans", "attachments", "links", "embeds"]


def requires_confirmation(criteria: PurgeCriteria, confirm_threshold: int) -> bool:
    """Return True when a purge requires explicit confirmation before deleting."""
    return (
        criteria.amount >= confirm_threshold
        or criteria.include_old
        or not criteria.skip_pinned
    )


def format_purge_summary(stats: PurgeStats, criteria: PurgeCriteria) -> str:
    """Format an accurate ephemeral result summary for the moderator."""
    header = "Purge cancelled." if stats.cancelled else "Purge complete."
    lines = [
        f"**{header}**",
        f"- Deleted: **{stats.deleted}** (requested up to {criteria.amount}, scanned {stats.scanned})",
        f"- Skipped (pinned): **{stats.skipped_pinned}**",
        f"- Skipped (≥14 days old): **{stats.skipped_too_old}**",
        f"- Failed: **{stats.failed}**",
        f"- Filters: `{criteria.describe_filters()}`",
    ]
    if stats.error_reason:
        lines.append(f"- Note: {stats.error_reason}")
    return "\n".join(lines)


class PurgeConfirmView(discord.ui.View):
    """Ephemeral confirmation prompt for large or destructive purge requests."""

    def __init__(self, moderator_id: int, timeout: float = 30.0) -> None:
        super().__init__(timeout=timeout)
        self.moderator_id = moderator_id
        self.confirmed: bool | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.moderator_id:
            await interaction.response.send_message(
                "Only the moderator who ran `/purge` can confirm or cancel it.",
                ephemeral=True,
            )
            return False
        return True

    def _disable_all(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

    @discord.ui.button(label="Confirm Purge", style=discord.ButtonStyle.danger)
    async def confirm_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button[PurgeConfirmView],
    ) -> None:
        self.confirmed = True
        self._disable_all()
        await interaction.response.edit_message(
            content="Confirmation received. Starting purge...",
            view=self,
        )
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button[PurgeConfirmView],
    ) -> None:
        self.confirmed = False
        self._disable_all()
        await interaction.response.edit_message(
            content="Purge cancelled. No messages were deleted.",
            view=self,
        )
        self.stop()


class PurgeCancelView(discord.ui.View):
    """Ephemeral view allowing the moderator to cancel an in-progress purge."""

    def __init__(self, moderator_id: int, cancel_event: asyncio.Event) -> None:
        super().__init__(timeout=300.0)
        self.moderator_id = moderator_id
        self.cancel_event = cancel_event

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.moderator_id:
            await interaction.response.send_message(
                "Only the moderator who started this purge can cancel it.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Cancel Running Purge", style=discord.ButtonStyle.secondary)
    async def cancel_run_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button[PurgeCancelView],
    ) -> None:
        self.cancel_event.set()
        button.disabled = True
        await interaction.response.edit_message(
            content="Cancellation requested. Stopping after the current operation...",
            view=self,
        )
        self.stop()


class PurgeCog(commands.Cog):
    """Cog providing the /purge moderation slash command."""

    def __init__(
        self,
        bot: commands.Bot,
        *,
        job_lock: ChannelJobLock | None = None,
        engine: PurgeEngine | None = None,
    ) -> None:
        self.bot = bot
        self.job_lock: ChannelJobLock = job_lock or getattr(bot, "job_lock", None) or ChannelJobLock()
        self.engine = engine or PurgeEngine()

    def _get_config_value(self, attr: str, default: Any) -> Any:
        config = getattr(self.bot, "config", None)
        return getattr(config, attr, default) if config is not None else default

    @app_commands.command(
        name="purge",
        description="Safely purge recent messages in this channel.",
    )
    @app_commands.describe(
        amount="Maximum number of matching messages to delete.",
        user="Only delete messages sent by this user.",
        keyword="Only delete messages containing this text (requires Message Content intent).",
        message_type="Only delete a specific type of message.",
        skip_pinned="Skip pinned messages (default: True).",
        include_old="Also delete messages >=14 days old one-by-one (slow).",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    async def purge(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, 5000],
        user: discord.Member | discord.User | None = None,
        keyword: str | None = None,
        message_type: MessageTypeChoice | None = None,
        skip_pinned: bool = True,
        include_old: bool = False,
    ) -> None:
        max_purge_amount = int(self._get_config_value("max_purge_amount", 500))
        confirm_threshold = int(self._get_config_value("confirm_threshold", 50))
        message_content_enabled = bool(self._get_config_value("enable_message_content_intent", False))
        audit_channel_id = self._get_config_value("audit_log_channel_id", None)

        if amount > max_purge_amount:
            await interaction.response.send_message(
                f"Requested amount `{amount}` exceeds the configured limit of `{max_purge_amount}`.",
                ephemeral=True,
            )
            return

        cleaned_keyword = keyword.strip() if keyword else None
        if (cleaned_keyword or message_type == "links") and not message_content_enabled:
            await interaction.response.send_message(
                "Filtering by `keyword` or `links` requires `ENABLE_MESSAGE_CONTENT_INTENT=true` "
                "and the Message Content privileged intent enabled in the Discord Developer Portal.",
                ephemeral=True,
            )
            return

        guild = interaction.guild
        channel = interaction.channel
        if guild is None or channel is None:
            await interaction.response.send_message(
                "This command can only be used inside a server channel.",
                ephemeral=True,
            )
            return

        bot_member = guild.me
        if bot_member is None and self.bot.user is not None:
            bot_member = guild.get_member(self.bot.user.id)

        perm_result = check_purge_permissions(interaction.user, bot_member, channel)
        if not perm_result.allowed:
            await interaction.response.send_message(
                perm_result.reason or "Missing permissions to purge messages in this channel.",
                ephemeral=True,
            )
            return

        if self.job_lock.is_locked(channel.id):
            await interaction.response.send_message(
                "A purge is already running in this channel. Please wait for it to finish.",
                ephemeral=True,
            )
            return

        criteria = PurgeCriteria(
            amount=amount,
            user_id=user.id if user is not None else None,
            keyword=cleaned_keyword,
            message_type=message_type,
            skip_pinned=skip_pinned,
            include_old=include_old,
        )

        used_confirmation = False
        if requires_confirmation(criteria, confirm_threshold):
            used_confirmation = True
            confirm_view = PurgeConfirmView(moderator_id=interaction.user.id)
            warnings: list[str] = []
            if amount >= confirm_threshold:
                warnings.append(f"large count (`{amount}`)")
            if include_old:
                warnings.append("1-by-1 deletion of messages ≥14 days old")
            if not skip_pinned:
                warnings.append("pinned messages included")

            prompt = (
                f"Please confirm purging up to **{amount}** matching message(s) in <#{channel.id}>.\n"
                f"- Triggers: {', '.join(warnings)}\n"
                f"- Filters: `{criteria.describe_filters()}`"
            )
            await interaction.response.send_message(prompt, view=confirm_view, ephemeral=True)
            timed_out = await confirm_view.wait()
            if timed_out or confirm_view.confirmed is not True:
                if timed_out:
                    confirm_view._disable_all()
                    await interaction.edit_original_response(
                        content="Purge confirmation timed out. No messages were deleted.",
                        view=confirm_view,
                    )
                return
        else:
            await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            async with self.job_lock.acquire(channel.id) as cancel_event:
                cancel_view = PurgeCancelView(
                    moderator_id=interaction.user.id,
                    cancel_event=cancel_event,
                )
                status_text = (
                    f"Purging up to **{amount}** matching message(s) in <#{channel.id}>..."
                )
                if used_confirmation:
                    await interaction.edit_original_response(content=status_text, view=cancel_view)
                else:
                    await interaction.edit_original_response(content=status_text, view=cancel_view)

                stats = await self.engine.execute(channel, criteria, cancel_event=cancel_event)
                cancel_view.stop()
        except ChannelBusyError:
            await interaction.edit_original_response(
                content="Another purge started in this channel before yours began.",
                view=None,
            )
            return

        summary = format_purge_summary(stats, criteria)
        await interaction.edit_original_response(content=summary, view=None)

        record = AuditLogRecord(
            guild_id=guild.id,
            channel_id=channel.id,
            moderator_id=interaction.user.id,
            deleted=stats.deleted,
            skipped_pinned=stats.skipped_pinned,
            skipped_too_old=stats.skipped_too_old,
            failed=stats.failed,
            cancelled=stats.cancelled,
            requested_amount=criteria.amount,
            filters_summary=criteria.describe_filters(),
        )
        try:
            await send_audit_log(self.bot, audit_channel_id, record)
        except Exception:
            LOGGER.exception("Unexpected error while sending purge audit log.")


async def setup(bot: commands.Bot) -> None:
    """Register PurgeCog on the bot."""
    await bot.add_cog(PurgeCog(bot))

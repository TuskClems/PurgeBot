"""Application entry point for DCPurge."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from collections.abc import Sequence

import discord
from discord import app_commands
from discord.ext import commands

from config import Config, ConfigError, TokenRedactingFilter, load_config
from services.job_lock import ChannelJobLock

LOGGER = logging.getLogger("dcpurge")


def configure_logging(level: str, token: str) -> logging.Logger:
    """Configure root logging with token redaction and return the bot logger."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root_logger = logging.getLogger()

    if not root_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
        )
        root_logger.addHandler(handler)

    root_logger.setLevel(numeric_level)
    redactor = TokenRedactingFilter(token)
    for handler in root_logger.handlers:
        handler.filters = [f for f in handler.filters if not isinstance(f, TokenRedactingFilter)]
        handler.addFilter(redactor)

    return LOGGER


def build_intents(enable_message_content: bool) -> discord.Intents:
    """Build minimal Discord gateway intents required for purge operations."""
    intents = discord.Intents.none()
    intents.guilds = True
    intents.guild_messages = True
    intents.message_content = enable_message_content
    return intents


class DCPurgeBot(commands.Bot):
    """Discord bot client managing slash command loading, locking, and lifecycle."""

    def __init__(self, config: Config) -> None:
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=build_intents(config.enable_message_content_intent),
        )
        self.config = config
        self.job_lock = ChannelJobLock()
        self.tree.on_error = self._on_app_command_error

    async def setup_hook(self) -> None:
        await self.load_extension("commands.purge")
        if self.config.guild_id is not None:
            guild = discord.Object(id=self.config.guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            LOGGER.info("Synced application commands to guild %s.", self.config.guild_id)
        else:
            await self.tree.sync()
            LOGGER.info("Synced global application commands.")

    async def on_ready(self) -> None:
        user_display = str(self.user) if self.user else "unknown"
        user_id = self.user.id if self.user else "unknown"
        LOGGER.info(
            "Connected as %s (id=%s) across %d guild(s).",
            user_display,
            user_id,
            len(self.guilds),
        )

    async def on_disconnect(self) -> None:
        LOGGER.warning("Gateway connection interrupted; discord.py will attempt reconnection.")

    async def on_resumed(self) -> None:
        LOGGER.info("Gateway session resumed.")

    async def close(self) -> None:
        cancelled = self.job_lock.cancel_all()
        if cancelled > 0:
            LOGGER.info("Cancelled %d active purge job(s) during shutdown.", cancelled)
        await super().close()

    async def _on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        LOGGER.error("Slash command error in %s: %s", interaction.command, error, exc_info=error)
        message = "An unexpected error occurred while running this command."
        if isinstance(error, app_commands.CommandOnCooldown):
            message = f"This command is on cooldown. Try again in {error.retry_after:.1f}s."
        elif isinstance(error, app_commands.MissingPermissions):
            message = "You do not have permission to use this command."
        elif isinstance(error, app_commands.NoPrivateMessage):
            message = "This command can only be used inside a server channel."

        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException:
            LOGGER.warning("Failed to send error response for slash command.")


async def _run_bot(config: Config) -> None:
    bot = DCPurgeBot(config)
    loop = asyncio.get_running_loop()

    def _request_shutdown(sig_name: str) -> None:
        LOGGER.info("Received %s; shutting down DCPurge gracefully.", sig_name)
        if not bot.is_closed():
            loop.create_task(bot.close())

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown, sig.name)
        except NotImplementedError:
            # Windows ProactorEventLoop does not implement add_signal_handler.
            pass

    async with bot:
        await bot.start(config.discord_token)


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="DCPurge Discord moderation purge bot")
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate environment configuration and exit without connecting to Discord.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Load configuration, configure logging, and run DCPurge."""
    args = _build_arg_parser().parse_args(list(argv) if argv is not None else None)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )
    try:
        config = load_config()
    except ConfigError as exc:
        LOGGER.error("Configuration error: %s", exc)
        return 1

    configure_logging(config.log_level, config.discord_token)

    if args.check_config:
        LOGGER.info("Configuration OK: %s", config)
        return 0

    try:
        asyncio.run(_run_bot(config))
    except KeyboardInterrupt:
        LOGGER.info("Shutdown requested via keyboard interrupt.")
    except discord.LoginFailure:
        LOGGER.error("Discord authentication failed. Verify DISCORD_TOKEN.")
        return 1
    except Exception:
        LOGGER.exception("Unexpected fatal error while running DCPurge.")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

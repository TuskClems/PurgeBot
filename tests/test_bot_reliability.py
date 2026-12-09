"""Stage 3 reliability, CLI config check, shutdown cancellation, and log redaction tests."""

from __future__ import annotations

import logging
from io import StringIO

import pytest

from bot import DCPurgeBot, configure_logging, main
from config import load_config


def test_main_check_config_succeeds_without_leaking_token(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "super-secret-check-config-token"
    monkeypatch.setenv("DISCORD_TOKEN", secret)
    monkeypatch.setenv("LOG_LEVEL", "INFO")

    with caplog.at_level(logging.INFO):
        exit_code = main(["--check-config"])

    assert exit_code == 0
    assert "Configuration OK" in caplog.text
    assert secret not in caplog.text


def test_main_check_config_fails_cleanly_when_token_missing(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)

    with caplog.at_level(logging.ERROR):
        exit_code = main(["--check-config"])

    assert exit_code == 1
    assert "Configuration error" in caplog.text


async def test_bot_close_cancels_active_channel_jobs() -> None:
    cfg = load_config({"DISCORD_TOKEN": "unit-test-token"}, load_dotenv_file=False)
    bot = DCPurgeBot(cfg)

    async with bot.job_lock.acquire(42) as cancel_event:
        assert cancel_event.is_set() is False
        await bot.close()
        assert cancel_event.is_set() is True


def test_configure_logging_redacts_token_in_exception_traceback() -> None:
    secret = "traceback-secret-token-999"
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    old_handlers = list(root.handlers)
    root.handlers = [handler]
    try:
        logger = configure_logging("INFO", secret)
        try:
            raise RuntimeError(f"Connection failed for {secret}")
        except RuntimeError:
            logger.exception("Fatal error with token %s", secret)
        output = stream.getvalue()
    finally:
        root.handlers = old_handlers

    assert secret not in output
    assert "[REDACTED]" in output

# DCPurge

A 24/7 Discord moderation purge bot built with **Python 3.12+** and **`discord.py` 2.x**, designed for **₱0/month** continuous hosting on an **Oracle Cloud Always Free Ubuntu VM** (with GitHub used strictly for source control).

## Features

- **`/purge` slash command** (guild-only, `Manage Messages` required by default):
  - `amount` (`1` to configurable `MAX_PURGE_AMOUNT`, default `500`, cap `5000`)
  - Optional filters: `user`, `keyword`, `message_type` (`bots`, `humans`, `attachments`, `links`, `embeds`)
  - `skip_pinned` (default `True`) to protect pinned messages
  - `include_old` (default `False`) to respect Discord's 14-day bulk-delete limit unless 1-by-1 deletion is explicitly enabled
- **Safety & Reliability**:
  - Moderator & bot channel permission checks (`View Channel`, `Read Message History`, `Manage Messages`)
  - Ephemeral confirmation prompt for large purges (`>= CONFIRM_THRESHOLD`), `include_old=True`, or `skip_pinned=False`
  - Live `Cancel Running Purge` button and per-channel locking (`ChannelJobLock`) to prevent overlapping purges
  - Rate-limit (`429`) retries, `10008` Unknown Message handling, permission-loss aborting, and accurate deleted/skipped/failed counts
  - Startup config validation (`--check-config`) and `TokenRedactingFilter` to prevent token leaks in logs/tracebacks
  - Optional moderation audit log embeds (`AUDIT_LOG_CHANNEL_ID`)
  - Zero paid APIs, zero external databases, zero paid subscriptions

## Project Structure

```text
DCPurge/
├── bot.py                    # Entrypoint, intents, graceful shutdown, --check-config
├── config.py                 # Env loading, validation, and token redaction filter
├── commands/
│   └── purge.py              # /purge slash command, confirmation & cancel views
├── services/
│   ├── job_lock.py           # Per-channel lock & cancellation registry
│   └── purge_engine.py       # History scanning, filtering, bulk & single deletion
├── utils/
│   ├── permissions.py        # Moderator & bot channel permission checks
│   └── audit_log.py          # Optional moderation audit embed logger
├── tests/                    # Automated pytest unit suite
├── deploy/
│   ├── dcpurge.service       # Ubuntu systemd unit template (auto-restart & boot start)
│   └── UBUNTU_SETUP.md       # Complete ₱0/month Oracle Cloud Always Free guide
├── .env.example              # Safe placeholder environment variables
├── .gitignore                # Excludes .env, venvs, caches, and secrets
├── requirements.txt          # Pinned runtime dependencies
├── requirements-dev.txt      # Runtime + pytest dependencies
├── pytest.ini
└── Dockerfile
```

## Local Setup & Testing

1. Create and activate a virtual environment:

   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # Linux / Ubuntu:
   source .venv/bin/activate
   ```

2. Install development dependencies:

   ```bash
   pip install -r requirements-dev.txt
   ```

3. Run the automated test suite:

   ```bash
   pytest -v
   ```

4. Validate environment configuration without connecting to Discord:

   ```bash
   # After copying .env.example to .env and setting DISCORD_TOKEN:
   python bot.py --check-config
   ```

## Environment Variables

| Variable | Required | Default | Description |
| :--- | :--- | :--- | :--- |
| `DISCORD_TOKEN` | Yes | — | Discord bot token (stored only in `.env`, never committed) |
| `GUILD_ID` | No | `None` | Server ID for instant slash-command sync (blank = global) |
| `AUDIT_LOG_CHANNEL_ID` | No | `None` | Optional channel ID for moderation purge summaries |
| `MAX_PURGE_AMOUNT` | No | `500` | Maximum messages allowed per `/purge` run (`1`–`5000`) |
| `CONFIRM_THRESHOLD` | No | `50` | Threshold triggering confirmation UI (`1`–`MAX_PURGE_AMOUNT`) |
| `ENABLE_MESSAGE_CONTENT_INTENT` | No | `false` | Required only for `keyword` and `message_type=links` filters |
| `LOG_LEVEL` | No | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL` |

## Docker (Optional Local / Container Run)

```bash
docker build -t dcpurge .
docker run --rm --env-file .env dcpurge
```

## Oracle Cloud Always Free Deployment (₱0/month)

See the full walkthrough in [deploy/UBUNTU_SETUP.md](deploy/UBUNTU_SETUP.md) and the systemd unit template in [deploy/dcpurge.service](deploy/dcpurge.service).

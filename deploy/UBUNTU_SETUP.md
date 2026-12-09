# Deploying DCPurge on Oracle Cloud Always Free Ubuntu (₱0/month)

This guide explains how to host **DCPurge** continuously on an **Oracle Cloud Infrastructure (OCI) Always Free** Ubuntu VM for **₱0/month**, using GitHub only for storing your source code.

> **Important rules for ₱0/month hosting:**
> - **Do not** use GitHub Actions as a permanent bot runtime. GitHub holds your repository; your Oracle Cloud Ubuntu VM runs `bot.py`.
> - **Do not** enable paid OCI upgrades, paid APIs, external managed databases, or paid add-ons.
> - **Never** commit `.env` or your Discord bot token to GitHub.

---

## 1. Oracle Cloud Always Free Eligibility & Free vs. Paid Resources

When creating an Oracle Cloud Free Tier account, Oracle asks for identity/card verification (temporary authorization check, ₱0 charged when staying within Always Free) and gives you a **30-day Free Trial credit** alongside **Always Free** resources.

- **Never click "Upgrade to Paid Account"** if you want a strict ₱0/month guarantee.
- Always Free resources remain **₱0/month after the 30-day trial expires**, as long as you stay inside Always Free limits.

### Always Free vs. Paid Resources

| Resource | Always Free (₱0/month) | Paid / Avoid (Costs Money if Upgraded) |
| :--- | :--- | :--- |
| **Compute (AMD)** | `VM.Standard.E2.1.Micro` (1/8 OCPU, 1 GB RAM) — up to **2 instances** | Any `E3`, `E4`, `E5`, or GPU shape |
| **Compute (ARM)** | `VM.Standard.A1.Flex` (Ampere) — up to **4 OCPUs and 24 GB RAM total** across Always Free instances (e.g., 1 OCPU / 6 GB RAM is plenty for DCPurge) | Exceeding 4 OCPUs or 24 GB RAM total |
| **Storage** | Boot + block volumes up to **200 GB total** (minimum boot volume is typically ~47 GB) | Total storage > 200 GB, extra backups beyond free quota, high-performance VPU tiers |
| **Networking** | **10 TB/month** outbound data transfer; **1 ephemeral public IPv4** attached to your VM; VCN + Security List | Extra reserved public IPs, paid Load Balancers beyond Always Free, FastConnect |
| **Operations** | Basic VM + `systemd` + `journalctl` on Ubuntu | OCI Bastion/Monitoring/Logging paid tiers or external DB services |

### If Oracle Cloud Cannot Provision a Free VM (Capacity / Region Limits)

Oracle Cloud's **Home Region** cannot be changed after signup, and popular regions often show **`Out of host capacity`** when creating `VM.Standard.A1.Flex` (ARM) instances:

1. **Switch Availability Domain (AD-1 / AD-2 / AD-3)** inside your Home Region and retry.
2. **Use `VM.Standard.E2.1.Micro` (AMD Always Free, 1 GB RAM)** — DCPurge is lightweight (~40–80 MB RAM) and runs comfortably on `E2.1.Micro`.
3. **Retry off-peak hours** if capacity is temporarily exhausted.
4. **Stop before paying:** If your Home Region has no Always Free capacity available right now, **do not upgrade to a paid account or provision a paid shape** — wait for Always Free capacity rather than incurring charges.

---

## 2. Create the Discord Application & Bot

1. Open the [Discord Developer Portal](https://discord.com/developers/applications) and click **New Application** (e.g., `DCPurge`).
2. Go to **Bot** → click **Reset Token** (or **Add Bot**) and copy your token privately. Never share or commit it.
3. Under **Privileged Gateway Intents**:
   - Leave **Presence Intent** and **Server Members Intent** **OFF**.
   - Leave **Message Content Intent** **OFF** unless you want `/purge` `keyword` or `message_type: links` filters (if you turn it ON in the portal, also set `ENABLE_MESSAGE_CONTENT_INTENT=true` in `.env`).

---

## 3. Invite the Bot with Minimal Permissions

1. In the Developer Portal, go to **OAuth2 → URL Generator**.
2. Under **Scopes**, select only:
   - `bot`
   - `applications.commands`
3. Under **Bot Permissions**, select only what DCPurge needs:
   - `View Channels`
   - `Read Message History`
   - `Manage Messages`
   *(Minimal permission integer: **`75776`**.)*
4. If you configure an optional `AUDIT_LOG_CHANNEL_ID`, grant the bot `Send Messages` and `Embed Links` **only inside that audit log channel** via Discord channel overrides.
5. Open the generated invite URL and authorize the bot into your server.

---

## 4. Provision the Oracle Cloud Always Free VM & Firewall

1. In Oracle Cloud Console, open **Compute → Instances → Create Instance**.
2. **Image:** Choose **Canonical Ubuntu 24.04** (or **22.04**, both provide Python 3.12+ or easy installation; Ubuntu 24.04 includes Python 3.12 out of the box).
3. **Shape:** Verify the **`Always Free-eligible`** badge is shown (`VM.Standard.E2.1.Micro` or `VM.Standard.A1.Flex` within free limits).
4. **Networking:** Use/create a VCN with a public subnet and **Assign a public IPv4 address**. Keep boot volume at default Always Free size (≤ 200 GB total).
5. **SSH Keys:** Download the generated private key (`.key`), and lock its permissions on your PC before connecting.
6. **Firewall / Security List:**
   - DCPurge only makes **outbound** HTTPS/WebSocket connections to Discord on `TCP 443`. **No inbound bot port is needed.**
   - In your OCI VCN **Default Security List**, keep **Ingress** limited to `TCP 22` (SSH — ideally restricted to your IP) and leave **Egress** allowing outbound `TCP 443` (default allow-all egress works).
   - Inside Ubuntu, keep `ufw` minimal:
     ```bash
     sudo ufw allow OpenSSH
     sudo ufw enable
     sudo ufw status
     ```

Connect via SSH from your local terminal:

```bash
chmod 600 ~/Downloads/ssh-key.key
ssh -i ~/Downloads/ssh-key.key ubuntu@<YOUR_VM_PUBLIC_IP>
```

---

## 5. Install Python 3.12+ and Dependencies on Ubuntu

Update packages and install Python + Git:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip git
python3 --version
```

*(On Ubuntu 24.04, `python3` is Python 3.12+. If using Ubuntu 22.04 where default `python3` is 3.10, install Python 3.12 before creating `.venv`.)*

Clone your GitHub repository into `/opt/dcpurge`:

```bash
sudo mkdir -p /opt/dcpurge
sudo chown ubuntu:ubuntu /opt/dcpurge
git clone https://github.com/TuskClems/PurgeBot.git /opt/dcpurge
cd /opt/dcpurge
```

Create the virtual environment and install pinned runtime dependencies:

```bash
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

---

## 6. Configure `.env` Securely & Register Slash Commands

Create `/opt/dcpurge/.env` from `.env.example` and restrict file permissions so only `ubuntu` can read it:

```bash
cp /opt/dcpurge/.env.example /opt/dcpurge/.env
chmod 600 /opt/dcpurge/.env
nano /opt/dcpurge/.env
```

Set at minimum:

```env
DISCORD_TOKEN=your_real_bot_token_here
GUILD_ID=your_server_id_for_instant_sync_or_leave_blank_for_global
AUDIT_LOG_CHANNEL_ID=
MAX_PURGE_AMOUNT=500
CONFIRM_THRESHOLD=50
ENABLE_MESSAGE_CONTENT_INTENT=false
LOG_LEVEL=INFO
```

Validate configuration locally without starting the bot:

```bash
/opt/dcpurge/.venv/bin/python /opt/dcpurge/bot.py --check-config
```

Expected output: `Configuration OK: Config(...)` with exit code `0` (and your token never printed).

### Slash Command Registration
- On startup, `DCPurgeBot.setup_hook()` automatically loads `commands.purge` and syncs `/purge`:
  - If `GUILD_ID` is set, commands sync **instantly** to that server (recommended when testing).
  - If `GUILD_ID` is blank, commands sync **globally** across all servers (Discord can take up to ~1 hour to propagate global commands).

---

## 7. Run Continuously with `systemd`

Install the provided unit file, reload `systemd`, enable auto-start on boot, and start the service:

```bash
sudo cp /opt/dcpurge/deploy/dcpurge.service /etc/systemd/system/dcpurge.service
sudo systemctl daemon-reload
sudo systemctl enable dcpurge
sudo systemctl start dcpurge
```

Because `deploy/dcpurge.service` sets `Restart=on-failure`, `RestartSec=5`, and `WantedBy=multi-user.target`, Ubuntu will automatically restart DCPurge if it crashes and start it automatically whenever the VM reboots.

---

## 8. Updating from GitHub & Checking Logs

### Check Service Status and Logs

```bash
# Check if DCPurge is active/running
sudo systemctl status dcpurge

# Follow live logs (Ctrl+C to exit)
sudo journalctl -u dcpurge -f

# Read the last 100 log lines
sudo journalctl -u dcpurge -n 100 --no-pager
```

*(Note: `TokenRedactingFilter` automatically masks `DISCORD_TOKEN` as `[REDACTED]` if it ever appears in log output or exception tracebacks.)*

### Update DCPurge After Pushing Changes to GitHub

1. Push your tested changes from your local PC to GitHub (`git push`).
2. SSH into your Oracle Cloud VM and run:

```bash
cd /opt/dcpurge
git pull
.venv/bin/pip install -r requirements.txt
.venv/bin/python bot.py --check-config
sudo systemctl restart dcpurge
sudo systemctl status dcpurge
```

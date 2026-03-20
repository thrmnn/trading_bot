"""Multi-backend notification dispatcher.

Supports openclaw (primary), Telegram, Discord, and a file fallback (always-on).
Configure via NOTIFICATION_BACKENDS env var (comma-separated).
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime

import requests

from bot.log import get_logger

logger = get_logger(__name__)

# Log-based fallback — always active
ALERTS_LOG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "alerts.log"
)


def _get_backends() -> list[str]:
    """Return enabled notification backends from env. Always includes 'file'."""
    raw = os.getenv("NOTIFICATION_BACKENDS", "openclaw,file")
    backends = [b.strip().lower() for b in raw.split(",") if b.strip()]
    if "file" not in backends:
        backends.append("file")
    return backends


# ---------------------------------------------------------------------------
# Backend implementations
# ---------------------------------------------------------------------------

def _send_openclaw(message: str) -> bool:
    """Send via openclaw system event."""
    try:
        result = subprocess.run(
            ["openclaw", "system", "event", "--text", message, "--mode", "now"],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode == 0:
            return True
        logger.error("openclaw failed: %s", result.stderr)
        return False
    except FileNotFoundError:
        logger.warning("openclaw binary not found")
        return False
    except Exception as e:
        logger.error("openclaw error: %s", e)
        return False


def _send_telegram(message: str) -> bool:
    """Send via Telegram Bot API."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        logger.warning("Telegram not configured (missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID)")
        return False
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        resp = requests.post(url, json={
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "Markdown",
            "disable_web_page_preview": True,
        }, timeout=15)
        if resp.status_code == 200:
            return True
        logger.error("Telegram API error %d: %s", resp.status_code, resp.text[:200])
        return False
    except Exception as e:
        logger.error("Telegram send failed: %s", e)
        return False


def _send_discord(message: str) -> bool:
    """Send via Discord webhook."""
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL", "")
    if not webhook_url:
        logger.warning("Discord not configured (missing DISCORD_WEBHOOK_URL)")
        return False
    try:
        resp = requests.post(webhook_url, json={"content": message}, timeout=15)
        if resp.status_code in (200, 204):
            return True
        logger.error("Discord webhook error %d: %s", resp.status_code, resp.text[:200])
        return False
    except Exception as e:
        logger.error("Discord send failed: %s", e)
        return False


def _send_file(message: str) -> bool:
    """Append to alerts.log file (always-on fallback)."""
    try:
        os.makedirs(os.path.dirname(ALERTS_LOG), exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(ALERTS_LOG, "a") as f:
            f.write(f"[{timestamp}] {message}\n{'='*60}\n")
        return True
    except Exception as e:
        logger.error("File alert fallback failed: %s", e)
        return False


_BACKENDS = {
    "openclaw": _send_openclaw,
    "telegram": _send_telegram,
    "discord": _send_discord,
    "file": _send_file,
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def send_notification(message: str, backends: list[str] | None = None) -> dict[str, bool]:
    """Send a notification to all configured backends.

    Args:
        message: The notification text.
        backends: Override backend list (default: from NOTIFICATION_BACKENDS env).

    Returns:
        Dict of {backend_name: success_bool}.
    """
    active = backends or _get_backends()
    results: dict[str, bool] = {}

    for name in active:
        fn = _BACKENDS.get(name)
        if fn is None:
            logger.warning("Unknown notification backend: %s", name)
            results[name] = False
            continue
        results[name] = fn(message)

    # If all non-file backends failed, ensure file gets the message
    non_file = {k: v for k, v in results.items() if k != "file"}
    if non_file and not any(non_file.values()) and "file" not in active:
        results["file"] = _send_file(message)

    successes = [k for k, v in results.items() if v]
    if successes:
        logger.info("Notification sent via: %s", ", ".join(successes))
    else:
        logger.error("All notification backends failed for message: %s", message[:100])

    return results

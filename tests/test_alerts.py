"""Tests for bot/alerts.py notification dispatcher."""

import pytest
from unittest.mock import patch, MagicMock


def test_file_fallback_always_active(tmp_path):
    """File fallback should always be in the backend list."""
    with patch.dict("os.environ", {"NOTIFICATION_BACKENDS": "telegram"}):
        from bot.alerts import _get_backends
        backends = _get_backends()
        assert "file" in backends
        assert "telegram" in backends


def test_send_notification_file_fallback(tmp_path):
    """send_notification should succeed with file fallback even if others fail."""
    log_file = tmp_path / "alerts.log"
    with patch("bot.alerts.ALERTS_LOG", str(log_file)):
        from bot.alerts import send_notification
        results = send_notification("Test message", backends=["file"])
        assert results["file"] is True
        assert "Test message" in log_file.read_text()


def test_send_notification_unknown_backend():
    """Unknown backends should be flagged but not crash."""
    from bot.alerts import send_notification
    results = send_notification("Test", backends=["nonexistent", "file"])
    assert results["nonexistent"] is False


def test_telegram_missing_config():
    """Telegram should fail gracefully if not configured."""
    with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}):
        from bot.alerts import _send_telegram
        assert _send_telegram("test") is False


def test_discord_missing_config():
    """Discord should fail gracefully if not configured."""
    with patch.dict("os.environ", {"DISCORD_WEBHOOK_URL": ""}):
        from bot.alerts import _send_discord
        assert _send_discord("test") is False


def test_openclaw_not_found():
    """openclaw should fail gracefully if binary not found."""
    with patch("subprocess.run", side_effect=FileNotFoundError):
        from bot.alerts import _send_openclaw
        assert _send_openclaw("test") is False


def test_default_backends():
    """Default should be openclaw + file."""
    with patch.dict("os.environ", {}, clear=False):
        # Remove NOTIFICATION_BACKENDS if set
        import os
        os.environ.pop("NOTIFICATION_BACKENDS", None)
        from bot.alerts import _get_backends
        backends = _get_backends()
        assert "openclaw" in backends
        assert "file" in backends

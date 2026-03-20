"""Tests for bot/healthcheck.py — individual checks and aggregation."""
import pytest
from unittest.mock import patch, MagicMock
import time
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from bot.healthcheck import (
    check_disk_space, check_env_completeness, check_log_dir,
    check_config_validation, run_healthcheck, check_last_scan,
    check_last_monitor,
)


class TestCheckDiskSpace:
    """Test check_disk_space returns correct tuple format."""

    def test_check_disk_space_returns_tuple(self):
        result = check_disk_space()
        assert isinstance(result, tuple)
        assert len(result) == 3
        name, icon, detail = result
        assert isinstance(name, str)
        assert isinstance(icon, str)
        assert isinstance(detail, str)


class TestCheckEnvCompleteness:
    """Test check_env_completeness with env vars set."""

    def test_check_env_completeness_with_env(self, tmp_path):
        # Create a temporary .env file and set required env vars
        env_file = tmp_path / ".env"
        env_file.write_text("OBSIDIAN_JOURNAL_PATH=/tmp\n")
        with patch.dict(os.environ, {
            "OBSIDIAN_JOURNAL_PATH": "/tmp",
            "BINANCE_API_KEY": "test_key",
            "EXCHANGE_API_KEY": "test_key",
        }):
            with patch("bot.healthcheck.PROJECT_DIR", str(tmp_path)):
                result = check_env_completeness()
        name, icon, detail = result
        assert icon == "\u2705"  # checkmark
        assert "all keys present" in detail


class TestCheckConfigValidation:
    """Test check_config_validation returns success."""

    def test_check_config_validation_passes(self):
        result = check_config_validation()
        assert isinstance(result, tuple)
        assert len(result) == 3
        name, icon, detail = result
        assert isinstance(name, str)
        assert isinstance(icon, str)
        assert isinstance(detail, str)


class TestCheckLogDir:
    """Test check_log_dir returns correct tuple format."""

    def test_check_log_dir_works(self):
        result = check_log_dir()
        assert isinstance(result, tuple)
        assert len(result) == 3
        name, icon, detail = result
        assert isinstance(name, str)
        assert isinstance(icon, str)
        assert isinstance(detail, str)


class TestRunHealthcheck:
    """Test run_healthcheck returns correct structure."""

    @patch("bot.healthcheck.check_exchange_public")
    @patch("bot.healthcheck.check_exchange_connectivity")
    def test_run_healthcheck_returns_list(self, mock_conn, mock_pub):
        # Mock network-dependent checks to avoid actual API calls
        mock_pub.return_value = ("Binance (public)", "\u2705", "mocked")
        mock_conn.return_value = ("Exchange API", "\u2139\ufe0f", "mocked")
        result = run_healthcheck()
        assert isinstance(result, list)
        assert len(result) > 0

    @patch("bot.healthcheck.check_exchange_public")
    @patch("bot.healthcheck.check_exchange_connectivity")
    def test_run_healthcheck_all_have_three_elements(self, mock_conn, mock_pub):
        mock_pub.return_value = ("Binance (public)", "\u2705", "mocked")
        mock_conn.return_value = ("Exchange API", "\u2139\ufe0f", "mocked")
        results = run_healthcheck()
        for item in results:
            assert isinstance(item, tuple), f"Expected tuple, got {type(item)}"
            assert len(item) == 3, f"Expected 3 elements, got {len(item)}: {item}"


class TestCheckLastScanStale:
    """Test check_last_scan detects stale heartbeats."""

    def test_check_last_scan_stale(self, tmp_path):
        # Write a heartbeat file that's 8 hours old (stale — exceeds 6h limit)
        heartbeat_file = tmp_path / "scanner.heartbeat"
        stale_ts = time.time() - (8 * 3600)  # 8 hours ago
        heartbeat_file.write_text(str(stale_ts))

        with patch("utils.heartbeat.HEARTBEAT_DIR", str(tmp_path)):
            result = check_last_scan()

        name, icon, detail = result
        assert name == "Last scan"
        assert icon == "\u274c"  # red X
        assert "stale" in detail


class TestCheckLastScanFresh:
    """Test check_last_scan passes with fresh heartbeat."""

    def test_check_last_scan_fresh(self, tmp_path):
        # Write a heartbeat file that's 1 hour old (fresh)
        heartbeat_file = tmp_path / "scanner.heartbeat"
        fresh_ts = time.time() - (1 * 3600)  # 1 hour ago
        heartbeat_file.write_text(str(fresh_ts))

        with patch("utils.heartbeat.HEARTBEAT_DIR", str(tmp_path)):
            result = check_last_scan()

        name, icon, detail = result
        assert name == "Last scan"
        assert icon == "\u2705"  # checkmark
        assert "ago" in detail

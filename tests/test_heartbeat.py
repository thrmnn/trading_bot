"""Tests for utils/heartbeat.py — record and check heartbeat timestamps."""
import pytest
import os
import time
import tempfile
from unittest.mock import patch
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from utils.heartbeat import record_heartbeat, check_heartbeat


@pytest.fixture(autouse=True)
def temp_heartbeat_dir(tmp_path):
    with patch('utils.heartbeat.HEARTBEAT_DIR', str(tmp_path)):
        yield tmp_path


class TestRecordHeartbeat:
    """Test that record_heartbeat creates a file."""

    def test_record_heartbeat_creates_file(self, tmp_path):
        record_heartbeat("test_scanner")
        heartbeat_file = tmp_path / "test_scanner.heartbeat"
        assert heartbeat_file.exists()
        content = heartbeat_file.read_text().strip()
        # Should be a valid float timestamp
        ts = float(content)
        assert ts > 0


class TestCheckHeartbeatFresh:
    """Test that a freshly recorded heartbeat is detected as fresh."""

    def test_check_heartbeat_fresh(self):
        record_heartbeat("fresh_test")
        ok, age = check_heartbeat("fresh_test")
        assert ok is True
        assert age < 5.0


class TestCheckHeartbeatStale:
    """Test that a heartbeat checked with max_age_seconds=0 is detected as stale."""

    def test_check_heartbeat_stale(self):
        record_heartbeat("stale_test")
        ok, age = check_heartbeat("stale_test", max_age_seconds=0)
        assert ok is False
        assert age >= 0


class TestCheckHeartbeatMissing:
    """Test that checking a never-recorded heartbeat returns (False, 0)."""

    def test_check_heartbeat_missing(self):
        ok, age = check_heartbeat("nonexistent_service")
        assert ok is False
        assert age == 0


class TestRecordAndCheckRoundtrip:
    """Test recording and checking a heartbeat end-to-end."""

    def test_record_and_check_roundtrip(self):
        record_heartbeat("test_scanner")
        ok, age = check_heartbeat("test_scanner")
        assert ok is True
        assert age < 5.0

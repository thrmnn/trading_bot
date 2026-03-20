"""Tests for web/app.py — FastAPI endpoints and auth."""

import json
import os
import sys
from unittest.mock import patch, MagicMock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


# ---------------------------------------------------------------------------
# Shared mock status & trades data
# ---------------------------------------------------------------------------

MOCK_STATUS = {
    "equity": 7500.0,
    "equity_peak": 7500.0,
    "drawdown_pct": 0.0,
    "daily_pnl": 0.0,
    "consecutive_losses": 0,
    "halted": False,
    "mode": "dry_run",
    "open_trades": 0,
    "closed_trades": 0,
    "win_rate": 0.0,
    "total_r": 0.0,
    "total_usd": 0.0,
    "expectancy": 0.0,
    "timestamp": "2026-03-20T12:00:00",
}

MOCK_TRADES: list = []


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def client():
    """Create a TestClient with mocked data sources.

    web/app.py calls setup_logging() at import time, so we must handle
    that. The _load_status and _load_trades functions are patched to avoid
    hitting disk or external services.
    """
    with (
        patch("web.app._load_status", return_value=MOCK_STATUS.copy()),
        patch("web.app._load_trades", return_value=MOCK_TRADES.copy()),
    ):
        # Import after patching to ensure the patched functions are used
        import web.app as web_module

        # Ensure auth is disabled for default tests
        original_user = web_module.BASIC_USER
        original_pass = web_module.BASIC_PASS
        web_module.BASIC_USER = ""
        web_module.BASIC_PASS = ""

        from fastapi.testclient import TestClient

        yield TestClient(web_module.app)

        web_module.BASIC_USER = original_user
        web_module.BASIC_PASS = original_pass


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_api_status_returns_json(client):
    """GET /api/status returns 200 and JSON with expected keys."""
    resp = client.get("/api/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "equity" in data
    assert "win_rate" in data
    assert "mode" in data


def test_api_trades_returns_list(client):
    """GET /api/trades returns 200 and a JSON list."""
    resp = client.get("/api/trades")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)


def test_auth_not_required_by_default(client):
    """With no BASIC_AUTH_USER set, endpoints are accessible without credentials."""
    resp = client.get("/api/status")
    assert resp.status_code == 200

    resp = client.get("/api/trades")
    assert resp.status_code == 200


def test_auth_required_when_configured():
    """When BASIC_AUTH_USER and BASIC_AUTH_PASS are set, 401 without creds, 200 with."""
    import web.app as web_module

    original_user = web_module.BASIC_USER
    original_pass = web_module.BASIC_PASS

    try:
        web_module.BASIC_USER = "admin"
        web_module.BASIC_PASS = "secret"

        with (
            patch("web.app._load_status", return_value=MOCK_STATUS.copy()),
            patch("web.app._load_trades", return_value=MOCK_TRADES.copy()),
        ):
            from fastapi.testclient import TestClient

            test_client = TestClient(web_module.app)

            # Without auth -> 401
            resp = test_client.get("/api/status")
            assert resp.status_code == 401

            # With correct auth -> 200
            resp = test_client.get("/api/status", auth=("admin", "secret"))
            assert resp.status_code == 200

            # With wrong auth -> 401
            resp = test_client.get("/api/status", auth=("admin", "wrong"))
            assert resp.status_code == 401
    finally:
        web_module.BASIC_USER = original_user
        web_module.BASIC_PASS = original_pass


def test_dashboard_html_renders(client):
    """GET / returns 200 and response contains HTML dashboard elements."""
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")
    body = resp.text
    assert "Trading Bot Dashboard" in body or "dashboard" in body.lower()
    # Check for common HTML structure
    assert "<html" in body.lower()


def test_api_status_fields(client):
    """Verify the status response contains all expected fields."""
    resp = client.get("/api/status")
    assert resp.status_code == 200
    data = resp.json()

    expected_fields = [
        "equity",
        "equity_peak",
        "drawdown_pct",
        "daily_pnl",
        "consecutive_losses",
        "halted",
        "mode",
        "open_trades",
        "closed_trades",
        "win_rate",
        "total_r",
        "total_usd",
        "expectancy",
        "timestamp",
    ]
    for field in expected_fields:
        assert field in data, f"Missing field: {field}"

    # Verify types for key fields
    assert isinstance(data["equity"], (int, float))
    assert isinstance(data["mode"], str)
    assert isinstance(data["halted"], bool)
    assert isinstance(data["open_trades"], int)


def test_api_analysis_endpoint():
    """GET /api/analysis returns 200 and JSON with 'analysis' and 'timestamp' keys."""
    import web.app as web_module

    original_user = web_module.BASIC_USER
    original_pass = web_module.BASIC_PASS

    try:
        web_module.BASIC_USER = ""
        web_module.BASIC_PASS = ""

        mock_drawdown = {
            "current_equity": 7500,
            "equity_peak": 7500,
            "consecutive_losses": 0,
            "halted_today": False,
            "daily_pnl": 0.0,
        }

        with (
            patch("web.app._load_status", return_value=MOCK_STATUS.copy()),
            patch("web.app._load_trades", return_value=MOCK_TRADES.copy()),
            patch("dashboard.load_paper_trades", return_value=[]),
            patch("dashboard.load_drawdown_state", return_value=mock_drawdown),
            patch("bot.ai_analysis.analyze_portfolio", return_value="Mock analysis"),
        ):
            from fastapi.testclient import TestClient

            test_client = TestClient(web_module.app)
            resp = test_client.get("/api/analysis")
            assert resp.status_code == 200
            data = resp.json()
            assert "analysis" in data
            assert "timestamp" in data
            assert data["analysis"] == "Mock analysis"
    finally:
        web_module.BASIC_USER = original_user
        web_module.BASIC_PASS = original_pass


def test_api_analysis_no_api_key():
    """Verify /api/analysis response contains 'unavailable' when no API key is set."""
    import web.app as web_module

    original_user = web_module.BASIC_USER
    original_pass = web_module.BASIC_PASS

    try:
        web_module.BASIC_USER = ""
        web_module.BASIC_PASS = ""

        mock_drawdown = {
            "current_equity": 7500,
            "equity_peak": 7500,
            "consecutive_losses": 0,
            "halted_today": False,
            "daily_pnl": 0.0,
        }

        with (
            patch("web.app._load_status", return_value=MOCK_STATUS.copy()),
            patch("web.app._load_trades", return_value=MOCK_TRADES.copy()),
            patch("dashboard.load_paper_trades", return_value=[]),
            patch("dashboard.load_drawdown_state", return_value=mock_drawdown),
            patch("bot.ai_analysis.OPENAI_API_KEY", ""),
        ):
            from fastapi.testclient import TestClient

            test_client = TestClient(web_module.app)
            resp = test_client.get("/api/analysis")
            assert resp.status_code == 200
            data = resp.json()
            assert "analysis" in data
            assert "unavailable" in data["analysis"].lower()
    finally:
        web_module.BASIC_USER = original_user
        web_module.BASIC_PASS = original_pass

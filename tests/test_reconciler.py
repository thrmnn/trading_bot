"""Tests for bot/reconciler.py — execution state and reconciliation."""

import json
import os
import sys
import tempfile

import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from bot.reconciler import ExecutionState, Discrepancy, reconcile, run_reconciliation
from paper.tracker import PaperTrade
from datetime import datetime, timezone


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_paper_trade(symbol="BTC/USDT", units=0.1):
    return PaperTrade(
        id="TEST_001",
        symbol=symbol,
        direction="long",
        strategy="Test",
        timeframe="4h",
        entry=50000.0,
        stop_loss=48000.0,
        tp1=52000.0,
        tp2=54000.0,
        tp3=56000.0,
        score=75,
        units=units,
        risk_amount=112.5,
        risk_pct=0.015,
        reasoning="test",
        opened_at=datetime.now(timezone.utc).isoformat(),
        status="open",
        units_remaining=units,
    )


@pytest.fixture
def temp_state_file(tmp_path):
    path = str(tmp_path / "execution_state.json")
    with patch("bot.reconciler.STATE_FILE", path):
        yield path


# ---------------------------------------------------------------------------
# ExecutionState tests
# ---------------------------------------------------------------------------


def test_execution_state_save_load_roundtrip(temp_state_file):
    """Create ExecutionState with orders, save to temp file, load back, verify data matches."""
    state = ExecutionState(
        orders={
            "BTC_001": {"entry_id": "ord_1", "sl_id": "ord_2", "tp1_id": "ord_3"},
            "ETH_002": {"entry_id": "ord_4"},
        },
        last_reconciled="2026-03-20T12:00:00",
    )
    state.save()

    loaded = ExecutionState.load()
    assert loaded.orders == state.orders
    assert loaded.last_reconciled == state.last_reconciled
    assert loaded.orders["BTC_001"]["entry_id"] == "ord_1"
    assert loaded.orders["ETH_002"]["entry_id"] == "ord_4"


def test_execution_state_load_missing_file(tmp_path):
    """Load from non-existent path. Returns default empty state."""
    path = str(tmp_path / "does_not_exist.json")
    with patch("bot.reconciler.STATE_FILE", path):
        state = ExecutionState.load()
    assert state.orders == {}
    assert state.last_reconciled == ""


def test_execution_state_load_corrupt_file(tmp_path):
    """Write invalid JSON to a file, load. Returns default state."""
    path = str(tmp_path / "corrupt_state.json")
    with open(path, "w") as f:
        f.write("{this is not valid json!!")
    with patch("bot.reconciler.STATE_FILE", path):
        state = ExecutionState.load()
    assert state.orders == {}
    assert state.last_reconciled == ""


# ---------------------------------------------------------------------------
# reconcile() tests
# ---------------------------------------------------------------------------


@patch("bot.reconciler.ExecutionState.save")
@patch("bot.reconciler.ExecutionState.load")
def test_reconcile_paper_only(mock_load, mock_save):
    """Paper trade exists but no exchange order for that symbol -> paper_only discrepancy."""
    mock_load.return_value = ExecutionState()

    paper_trade = make_paper_trade(symbol="BTC/USDT")

    mock_executor_cls = MagicMock()
    mock_executor = MagicMock()
    mock_executor_cls.return_value = mock_executor
    mock_executor.get_open_orders.return_value = []  # No exchange orders

    with patch("bot.reconciler.get_open_trades", return_value=[paper_trade]) if hasattr(__import__("bot.reconciler", fromlist=["get_open_trades"]), "get_open_trades") else patch("paper.tracker.get_open_trades", return_value=[paper_trade]):
        pass

    # Need to patch the imports inside reconcile()
    with (
        patch("paper.tracker.get_open_trades", return_value=[paper_trade]),
        patch("config.LIVE_EXECUTION_ENABLED", True),
        patch("config.TESTNET_MODE", True),
        patch("bot.executor.ExchangeExecutor", mock_executor_cls),
    ):
        result = reconcile()

    assert len(result) == 1
    assert result[0].kind == "paper_only"
    assert "BTC/USDT" in result[0].detail


@patch("bot.reconciler.ExecutionState.save")
@patch("bot.reconciler.ExecutionState.load")
def test_reconcile_exchange_only(mock_load, mock_save):
    """Exchange has orders but no matching paper trade -> exchange_only discrepancy."""
    mock_load.return_value = ExecutionState()

    mock_executor_cls = MagicMock()
    mock_executor = MagicMock()
    mock_executor_cls.return_value = mock_executor
    mock_executor.get_open_orders.return_value = [
        {"symbol": "ETH/USDT", "id": "123"},
    ]

    with (
        patch("paper.tracker.get_open_trades", return_value=[]),
        patch("config.LIVE_EXECUTION_ENABLED", True),
        patch("config.TESTNET_MODE", True),
        patch("bot.executor.ExchangeExecutor", mock_executor_cls),
    ):
        result = reconcile()

    assert len(result) == 1
    assert result[0].kind == "exchange_only"
    assert "ETH/USDT" in result[0].detail


@patch("bot.reconciler.ExecutionState.save")
@patch("bot.reconciler.ExecutionState.load")
def test_reconcile_no_discrepancies(mock_load, mock_save):
    """Both paper and exchange have same symbol with matching position size -> no discrepancies."""
    mock_load.return_value = ExecutionState()

    paper_trade = make_paper_trade(symbol="BTC/USDT", units=0.1)

    mock_executor_cls = MagicMock()
    mock_executor = MagicMock()
    mock_executor_cls.return_value = mock_executor
    mock_executor.get_open_orders.return_value = [
        {"symbol": "BTC/USDT", "id": "ord_1"},
    ]
    # Position matches paper trade units
    mock_executor.get_position.return_value = {
        "symbol": "BTC/USDT",
        "contracts": 0.1,
        "side": "long",
    }

    with (
        patch("paper.tracker.get_open_trades", return_value=[paper_trade]),
        patch("config.LIVE_EXECUTION_ENABLED", True),
        patch("config.TESTNET_MODE", True),
        patch("bot.executor.ExchangeExecutor", mock_executor_cls),
    ):
        result = reconcile()

    assert len(result) == 0


@patch("bot.reconciler.ExecutionState.save")
@patch("bot.reconciler.ExecutionState.load")
def test_reconcile_position_mismatch(mock_load, mock_save):
    """Same symbol in both but position size differs by >5% -> position_mismatch discrepancy."""
    mock_load.return_value = ExecutionState()

    paper_trade = make_paper_trade(symbol="BTC/USDT", units=0.1)

    mock_executor_cls = MagicMock()
    mock_executor = MagicMock()
    mock_executor_cls.return_value = mock_executor
    mock_executor.get_open_orders.return_value = [
        {"symbol": "BTC/USDT", "id": "ord_1"},
    ]
    # Position size differs by >5% (0.08 vs 0.1 = 20% mismatch)
    mock_executor.get_position.return_value = {
        "symbol": "BTC/USDT",
        "contracts": 0.08,
        "side": "long",
    }

    with (
        patch("paper.tracker.get_open_trades", return_value=[paper_trade]),
        patch("config.LIVE_EXECUTION_ENABLED", True),
        patch("config.TESTNET_MODE", True),
        patch("bot.executor.ExchangeExecutor", mock_executor_cls),
    ):
        result = reconcile()

    mismatches = [d for d in result if d.kind == "position_mismatch"]
    assert len(mismatches) == 1
    assert "BTC/USDT" in mismatches[0].detail


def test_reconcile_execution_disabled():
    """When LIVE_EXECUTION_ENABLED=False, returns empty list (no exchange comparison)."""
    with (
        patch("paper.tracker.get_open_trades", return_value=[make_paper_trade()]),
        patch("config.LIVE_EXECUTION_ENABLED", False),
    ):
        result = reconcile()

    assert result == []


def test_run_reconciliation_output(capsys):
    """Call run_reconciliation() with mocked reconcile. Verify no crash."""
    with (
        patch("bot.reconciler.reconcile", return_value=[]),
        patch("bot.reconciler.ExecutionState.load", return_value=ExecutionState()),
    ):
        run_reconciliation()

    captured = capsys.readouterr()
    assert "RECONCILIATION" in captured.out
    assert "All clear" in captured.out


def test_run_reconciliation_with_discrepancies(capsys):
    """Verify run_reconciliation prints discrepancies when they exist."""
    discs = [
        Discrepancy(symbol="BTC/USDT", kind="paper_only", detail="Paper trade open for BTC/USDT"),
    ]
    with (
        patch("bot.reconciler.reconcile", return_value=discs),
        patch("bot.reconciler.ExecutionState.load", return_value=ExecutionState()),
    ):
        run_reconciliation()

    captured = capsys.readouterr()
    assert "1 discrepancy" in captured.out
    assert "paper_only" in captured.out

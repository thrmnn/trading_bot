"""Tests for bot/executor.py — live exchange order execution."""

import importlib
import os
from unittest.mock import MagicMock, patch

import pytest

from strategy.base import Signal
from risk.manager import PositionSize


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_signal(
    symbol: str = "BTC/USDT",
    direction: str = "long",
    entry: float = 50000.0,
    stop_loss: float = 49500.0,
    tp1: float = 51000.0,
    tp2: float = 52000.0,
    tp3: float = 53000.0,
    score: int = 80,
) -> Signal:
    return Signal(
        symbol=symbol,
        direction=direction,
        strategy="Test",
        entry=entry,
        stop_loss=stop_loss,
        tp1=tp1,
        tp2=tp2,
        tp3=tp3,
        score=score,
        timeframe="4h",
        reasoning="unit test signal",
    )


def _make_position(units: float = 0.005, risk_amount: float = 50.0) -> PositionSize:
    return PositionSize(
        units=units,
        risk_amount=risk_amount,
        risk_pct=0.015,
        leverage_suggested=1.0,
        approved=True,
    )


def _make_mock_exchange(mock_ccxt):
    """Create and wire a mock exchange class + instance onto mock_ccxt.binance."""
    mock_exchange_cls = MagicMock()
    mock_exchange_instance = MagicMock()
    mock_exchange_cls.return_value = mock_exchange_instance
    mock_ccxt.binance = mock_exchange_cls
    # Configure defaults for hardening methods
    mock_exchange_instance.amount_to_precision.side_effect = lambda sym, amt: str(round(amt, 8))
    mock_exchange_instance.markets = {"BTC/USDT": {}}
    mock_exchange_instance.market.return_value = {
        "limits": {"amount": {"min": 0}, "cost": {"min": 0}},
        "precision": {"amount": 8, "price": 8},
    }
    return mock_exchange_instance


def _build_executor(env_overrides: dict, mock_ccxt):
    """Reload config with env overrides, patch ccxt on bot.executor, return module + mock exchange.

    This ensures:
    1. Config picks up the patched env vars
    2. bot.executor.ccxt is replaced with the mock (after reload)
    """
    import config
    importlib.reload(config)

    import bot.executor as executor_mod
    # Reload so it picks up the new config values
    importlib.reload(executor_mod)
    # Now replace the ccxt reference in the reloaded module with our mock
    executor_mod.ccxt = mock_ccxt

    return executor_mod


# ---------------------------------------------------------------------------
# ExecutionResult dataclass
# ---------------------------------------------------------------------------

class TestExecutionResult:
    def test_fields_present(self):
        from bot.executor import ExecutionResult

        result = ExecutionResult(
            signal_id="BTCUSDT_20260320_120000",
            symbol="BTC/USDT",
            direction="long",
        )
        assert result.signal_id == "BTCUSDT_20260320_120000"
        assert result.symbol == "BTC/USDT"
        assert result.direction == "long"
        assert result.status == "dry_run"
        assert result.error is None
        assert result.entry_order_id is None
        assert result.sl_order_id is None
        assert result.tp1_order_id is None
        assert result.tp2_order_id is None
        assert result.tp3_order_id is None
        assert result.timestamp  # non-empty

    def test_str_representation(self):
        from bot.executor import ExecutionResult

        result = ExecutionResult(
            signal_id="test",
            symbol="ETH/USDT",
            direction="short",
            status="failed",
            error="API timeout",
        )
        text = str(result)
        assert "[FAILED]" in text
        assert "ETH/USDT" in text
        assert "SHORT" in text
        assert "API timeout" in text

    def test_all_status_values(self):
        from bot.executor import ExecutionResult

        for status in ("filled", "placed", "failed", "dry_run"):
            result = ExecutionResult(
                signal_id="x", symbol="BTC/USDT", direction="long", status=status,
            )
            assert result.status == status


# ---------------------------------------------------------------------------
# ExchangeExecutor — dry-run mode
# ---------------------------------------------------------------------------

class TestDryRunMode:
    """Execution disabled by default -> all calls return dry_run status."""

    def test_dry_run_returns_dry_run_status(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "false",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "",
            "EXCHANGE_API_SECRET": "",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            signal = _make_signal()
            position = _make_position()

            result = executor.execute_signal(signal, position)

            assert result.status == "dry_run"
            assert result.entry_order_id == "dry_run"
            assert result.sl_order_id == "dry_run"
            assert result.tp1_order_id == "dry_run"
            assert result.tp2_order_id == "dry_run"
            assert result.tp3_order_id == "dry_run"
            mock_exchange.create_limit_order.assert_not_called()

    def test_execution_disabled_by_default(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "false",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "",
            "EXCHANGE_API_SECRET": "",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            _make_mock_exchange(mock_ccxt)
            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            assert not executor.execution_enabled


# ---------------------------------------------------------------------------
# ExchangeExecutor — live execution (mocked CCXT)
# ---------------------------------------------------------------------------

class TestLiveExecution:
    def test_places_all_orders(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "test_key",
            "EXCHANGE_API_SECRET": "test_secret",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            mock_exchange.create_limit_order.return_value = {"id": "order_123"}
            mock_exchange.create_order.return_value = {"id": "sl_456"}

            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            signal = _make_signal()
            position = _make_position()

            result = executor.execute_signal(signal, position)

            assert result.status == "placed"
            assert result.entry_order_id == "order_123"
            assert result.sl_order_id == "sl_456"
            # 1 entry + 3 TP limit orders = 4 calls to create_limit_order
            assert mock_exchange.create_limit_order.call_count == 4
            # 1 SL order via create_order
            assert mock_exchange.create_order.call_count == 1

    def test_entry_failure_returns_failed(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "test_key",
            "EXCHANGE_API_SECRET": "test_secret",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            mock_exchange.create_limit_order.side_effect = Exception("API error")

            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            signal = _make_signal()
            position = _make_position()

            result = executor.execute_signal(signal, position)

            assert result.status == "failed"
            assert "Entry order failed" in result.error


# ---------------------------------------------------------------------------
# Max order value check
# ---------------------------------------------------------------------------

class TestMaxOrderValue:
    def test_rejects_order_exceeding_max_value(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "MAX_ORDER_VALUE": "100",
            "EXCHANGE_API_KEY": "key",
            "EXCHANGE_API_SECRET": "secret",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)

            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            signal = _make_signal(entry=50000.0)
            # 0.005 * 50000 = $250, which exceeds $100 limit
            position = _make_position(units=0.005)

            result = executor.execute_signal(signal, position)

            assert result.status == "failed"
            assert "exceeds max" in result.error
            mock_exchange.create_limit_order.assert_not_called()


# ---------------------------------------------------------------------------
# Emergency shutdown
# ---------------------------------------------------------------------------

class TestEmergencyShutdown:
    def test_emergency_shutdown_does_not_crash(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "false",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "",
            "EXCHANGE_API_SECRET": "",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            mock_exchange.fetch_open_orders.return_value = []
            mock_exchange.fetch_positions.return_value = []

            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            summary = executor.emergency_shutdown()

            assert isinstance(summary, dict)
            assert len(summary) > 0

    def test_emergency_shutdown_handles_exchange_errors(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "false",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "",
            "EXCHANGE_API_SECRET": "",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            mock_exchange.fetch_open_orders.side_effect = Exception("Network error")
            mock_exchange.fetch_positions.side_effect = Exception("Network error")

            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            summary = executor.emergency_shutdown()
            assert isinstance(summary, dict)


# ---------------------------------------------------------------------------
# Order management methods
# ---------------------------------------------------------------------------

class TestOrderManagement:
    def test_cancel_order_success(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "false",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "",
            "EXCHANGE_API_SECRET": "",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            _make_mock_exchange(mock_ccxt)
            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            assert executor.cancel_order("order_123", "BTC/USDT") is True
            executor.exchange.cancel_order.assert_called_once_with("order_123", "BTC/USDT")

    def test_cancel_order_failure(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "false",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "",
            "EXCHANGE_API_SECRET": "",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)

            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            executor.exchange.cancel_order.side_effect = Exception("Not found")
            assert executor.cancel_order("order_999", "BTC/USDT") is False

    def test_get_open_orders_for_symbol(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "false",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "",
            "EXCHANGE_API_SECRET": "",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            _make_mock_exchange(mock_ccxt)
            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            executor.exchange.fetch_open_orders.return_value = [
                {"id": "1", "symbol": "BTC/USDT", "side": "buy"},
            ]
            orders = executor.get_open_orders("BTC/USDT")
            assert len(orders) == 1
            assert orders[0]["id"] == "1"

    def test_close_position_no_position(self):
        env = {
            "LIVE_EXECUTION_ENABLED": "false",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "",
            "EXCHANGE_API_SECRET": "",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            _make_mock_exchange(mock_ccxt)
            mod = _build_executor(env, mock_ccxt)

            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)
            executor.exchange.fetch_positions.return_value = []
            assert executor.close_position("BTC/USDT") is True
            executor.exchange.create_market_order.assert_not_called()

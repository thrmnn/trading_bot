"""Tests for executor hardening -- lot rounding, min order validation, retry, partial fills."""
import importlib
import os
import sys
from unittest.mock import MagicMock, patch, call
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import ccxt
from strategy.base import Signal
from risk.manager import PositionSize


# ---------------------------------------------------------------------------
# Helpers (same pattern as test_executor.py)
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
    # Default: amount_to_precision returns the value unchanged (as string)
    mock_exchange_instance.amount_to_precision.side_effect = lambda sym, amt: str(amt)
    # Default: markets is truthy so load_markets is not called
    mock_exchange_instance.markets = {"BTC/USDT": {}}
    # Default: market() returns empty limits/precision (passes validation)
    mock_exchange_instance.market.return_value = {
        "limits": {"amount": {"min": 0}, "cost": {"min": 0}},
        "precision": {"amount": 8, "price": 8},
    }
    return mock_exchange_instance


def _build_executor(env_overrides: dict, mock_ccxt):
    """Reload config with env overrides, patch ccxt on bot.executor, return module."""
    import config
    importlib.reload(config)

    import bot.executor as executor_mod
    importlib.reload(executor_mod)
    executor_mod.ccxt = mock_ccxt

    return executor_mod


# ---------------------------------------------------------------------------
# Test: Lot size rounding
# ---------------------------------------------------------------------------

class TestLotSizeRounding:
    def test_lot_size_rounding(self):
        """amount_to_precision is called and its return value is used for order units."""
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "key",
            "EXCHANGE_API_SECRET": "secret",
            "MAX_ORDER_VALUE": "10000",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            # amount_to_precision rounds to 3 decimals
            mock_exchange.amount_to_precision.side_effect = lambda sym, amt: str(round(amt, 3))
            mock_exchange.create_limit_order.return_value = {"id": "entry_1", "filled": 0}
            mock_exchange.create_order.return_value = {"id": "sl_1"}

            mod = _build_executor(env, mock_ccxt)
            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)

            signal = _make_signal(entry=100.0)  # low price so order value < max
            position = _make_position(units=1.23456789)

            result = executor.execute_signal(signal, position)

            assert result.status == "placed"
            # The entry order should use the rounded value
            entry_call = mock_exchange.create_limit_order.call_args_list[0]
            actual_units = entry_call[0][2]  # positional arg: units
            assert actual_units == 1.235  # rounded to 3 decimals


# ---------------------------------------------------------------------------
# Test: Minimum order rejection
# ---------------------------------------------------------------------------

class TestMinOrderRejection:
    def test_min_order_rejection(self):
        """Order with units below min_amount is rejected."""
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "key",
            "EXCHANGE_API_SECRET": "secret",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            # Exchange requires min 0.001 BTC
            mock_exchange.market.return_value = {
                "limits": {"amount": {"min": 0.001}, "cost": {"min": 0}},
                "precision": {"amount": 8, "price": 8},
            }

            mod = _build_executor(env, mock_ccxt)
            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)

            signal = _make_signal()
            position = _make_position(units=0.0001)  # below min_amount

            result = executor.execute_signal(signal, position)

            assert result.status == "failed"
            assert "below min amount" in result.error
            mock_exchange.create_limit_order.assert_not_called()

    def test_min_notional_rejection(self):
        """Order with notional value below min_cost is rejected."""
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "key",
            "EXCHANGE_API_SECRET": "secret",
        }
        mock_ccxt = MagicMock()
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            # Exchange requires min $10 notional
            mock_exchange.market.return_value = {
                "limits": {"amount": {"min": 0}, "cost": {"min": 10.0}},
                "precision": {"amount": 8, "price": 8},
            }

            mod = _build_executor(env, mock_ccxt)
            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)

            signal = _make_signal(entry=1.0)  # $1 price
            position = _make_position(units=5.0)  # 5 * $1 = $5, below $10 min

            result = executor.execute_signal(signal, position)

            assert result.status == "failed"
            assert "below min cost" in result.error
            mock_exchange.create_limit_order.assert_not_called()


# ---------------------------------------------------------------------------
# Test: Retry logic
# ---------------------------------------------------------------------------

class TestRetryLogic:
    def test_retry_on_network_error(self):
        """Order succeeds on second attempt after NetworkError."""
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "key",
            "EXCHANGE_API_SECRET": "secret",
            "MAX_ORDER_VALUE": "10000",
        }
        mock_ccxt = MagicMock()
        # Wire up real ccxt exception classes on the mock
        mock_ccxt.NetworkError = ccxt.NetworkError
        mock_ccxt.RequestTimeout = ccxt.RequestTimeout
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            # First call raises NetworkError, second succeeds
            mock_exchange.create_limit_order.side_effect = [
                ccxt.NetworkError("connection reset"),
                {"id": "entry_1", "filled": 0},
                {"id": "tp1_1"},
                {"id": "tp2_1"},
                {"id": "tp3_1"},
            ]
            mock_exchange.create_order.return_value = {"id": "sl_1"}

            mod = _build_executor(env, mock_ccxt)
            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)

            signal = _make_signal(entry=100.0)
            position = _make_position(units=1.0)

            with patch("time.sleep"):  # skip actual sleep
                result = executor.execute_signal(signal, position)

            assert result.status == "placed"
            assert result.entry_order_id == "entry_1"
            # create_limit_order called: 1 fail + 1 success entry + 3 TP = 5
            assert mock_exchange.create_limit_order.call_count == 5

    def test_retry_exhausted_raises(self):
        """After 3 retries, the NetworkError propagates and order fails."""
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "key",
            "EXCHANGE_API_SECRET": "secret",
            "MAX_ORDER_VALUE": "10000",
        }
        mock_ccxt = MagicMock()
        mock_ccxt.NetworkError = ccxt.NetworkError
        mock_ccxt.RequestTimeout = ccxt.RequestTimeout
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            # Always fails
            mock_exchange.create_limit_order.side_effect = ccxt.NetworkError("timeout")

            mod = _build_executor(env, mock_ccxt)
            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)

            signal = _make_signal(entry=100.0)
            position = _make_position(units=1.0)

            with patch("time.sleep"):
                result = executor.execute_signal(signal, position)

            assert result.status == "failed"
            assert "Entry order failed" in result.error
            # 3 attempts for entry
            assert mock_exchange.create_limit_order.call_count == 3


# ---------------------------------------------------------------------------
# Test: Partial fill handling
# ---------------------------------------------------------------------------

class TestPartialFill:
    def test_partial_fill_adjusts_tp_sizes(self):
        """When entry is partially filled, TP sizes are proportionally reduced."""
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "key",
            "EXCHANGE_API_SECRET": "secret",
            "MAX_ORDER_VALUE": "10000",
        }
        mock_ccxt = MagicMock()
        mock_ccxt.NetworkError = ccxt.NetworkError
        mock_ccxt.RequestTimeout = ccxt.RequestTimeout
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            # Entry returns partial fill: requested 0.005, filled 0.003
            mock_exchange.create_limit_order.return_value = {"id": "entry_1", "filled": 0.003}
            mock_exchange.create_order.return_value = {"id": "sl_1"}

            # Track the units passed to TP orders
            tp_units_received = []
            original_create = mock_exchange.create_limit_order.return_value

            def capture_create(symbol, side, units, price):
                tp_units_received.append(units)
                return {"id": f"order_{len(tp_units_received)}"}

            mod = _build_executor(env, mock_ccxt)
            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)

            signal = _make_signal(entry=100.0)
            position = _make_position(units=0.005)

            # Use side_effect to capture all calls after first (entry)
            call_count = [0]

            def create_limit_side_effect(symbol, side, units, price):
                call_count[0] += 1
                if call_count[0] == 1:
                    # Entry order - partial fill
                    return {"id": "entry_1", "filled": 0.003}
                else:
                    # TP orders - record the units
                    tp_units_received.append(units)
                    return {"id": f"tp_{call_count[0]}"}

            mock_exchange.create_limit_order.side_effect = create_limit_side_effect

            result = executor.execute_signal(signal, position)

            assert result.status == "placed"
            # fill_ratio = 0.003 / 0.005 = 0.6
            # Original TP units: 0.005 * 0.40 = 0.002, * 0.35 = 0.00175, * 0.25 = 0.00125
            # After partial fill adjustment (* 0.6): 0.0012, 0.00105, 0.00075
            assert len(tp_units_received) == 3
            for tp_size in tp_units_received:
                # All TP sizes should be smaller than the original (unadjusted) TP1
                assert tp_size < 0.002  # original TP1 = 0.002


# ---------------------------------------------------------------------------
# Test: Validate order passes for valid order
# ---------------------------------------------------------------------------

class TestValidateOrderPasses:
    def test_validate_order_passes_for_valid_order(self):
        """Happy path: valid order passes validation."""
        env = {
            "LIVE_EXECUTION_ENABLED": "true",
            "TESTNET_MODE": "true",
            "EXCHANGE_API_KEY": "key",
            "EXCHANGE_API_SECRET": "secret",
            "MAX_ORDER_VALUE": "10000",
        }
        mock_ccxt = MagicMock()
        mock_ccxt.NetworkError = ccxt.NetworkError
        mock_ccxt.RequestTimeout = ccxt.RequestTimeout
        with patch.dict(os.environ, env):
            mock_exchange = _make_mock_exchange(mock_ccxt)
            mock_exchange.market.return_value = {
                "limits": {"amount": {"min": 0.001}, "cost": {"min": 5.0}},
                "precision": {"amount": 8, "price": 8},
            }
            mock_exchange.create_limit_order.return_value = {"id": "entry_1", "filled": 0}
            mock_exchange.create_order.return_value = {"id": "sl_1"}

            mod = _build_executor(env, mock_ccxt)
            executor = mod.ExchangeExecutor(exchange_id="binance", testnet=True)

            # units=1.0 > min_amount=0.001, notional=1.0*100=$100 > min_cost=$5
            signal = _make_signal(entry=100.0)
            position = _make_position(units=1.0)

            result = executor.execute_signal(signal, position)

            assert result.status == "placed"
            assert result.entry_order_id == "entry_1"

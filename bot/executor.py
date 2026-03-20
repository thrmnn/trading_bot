"""Live exchange order execution via CCXT.

Bridges approved signals to actual exchange orders. Supports dry-run mode,
testnet/sandbox, and emergency shutdown. All order placement is wrapped in
try/except with logging.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal, Optional

import ccxt

from bot.log import get_logger
from config import (
    LIVE_EXECUTION_ENABLED,
    TESTNET_MODE,
    EXCHANGE_ID,
    MAX_ORDER_VALUE,
    PARTIAL_EXIT_RATIOS,
    WATCHLIST,
)
from risk.manager import PositionSize
from strategy.base import Signal

logger = get_logger(__name__)


@dataclass
class ExecutionResult:
    """Result of an order execution attempt."""

    signal_id: str
    symbol: str
    direction: str
    entry_order_id: Optional[str] = None
    sl_order_id: Optional[str] = None
    tp1_order_id: Optional[str] = None
    tp2_order_id: Optional[str] = None
    tp3_order_id: Optional[str] = None
    status: Literal["filled", "placed", "failed", "dry_run"] = "dry_run"
    error: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __str__(self) -> str:
        status_icon = {
            "filled": "[FILLED]",
            "placed": "[PLACED]",
            "failed": "[FAILED]",
            "dry_run": "[DRY RUN]",
        }
        icon = status_icon.get(self.status, "[?]")
        lines = [
            f"{icon} {self.symbol} {self.direction.upper()}",
            f"  Entry order:  {self.entry_order_id or 'N/A'}",
            f"  SL order:     {self.sl_order_id or 'N/A'}",
            f"  TP1 order:    {self.tp1_order_id or 'N/A'}",
            f"  TP2 order:    {self.tp2_order_id or 'N/A'}",
            f"  TP3 order:    {self.tp3_order_id or 'N/A'}",
            f"  Status:       {self.status}",
        ]
        if self.error:
            lines.append(f"  Error:        {self.error}")
        return "\n".join(lines)


class ExchangeExecutor:
    """Execute orders on a live exchange via CCXT.

    Safety defaults:
    - Execution is disabled unless LIVE_EXECUTION_ENABLED=true
    - Testnet/sandbox mode is on by default
    - Max single order value is capped (default $500)
    """

    def __init__(
        self,
        exchange_id: str = EXCHANGE_ID,
        testnet: bool = TESTNET_MODE,
    ) -> None:
        self.exchange_id = exchange_id
        self.testnet = testnet
        self.execution_enabled = LIVE_EXECUTION_ENABLED
        self.max_order_value = MAX_ORDER_VALUE

        api_key = os.getenv("EXCHANGE_API_KEY", "")
        api_secret = os.getenv("EXCHANGE_API_SECRET", "")

        exchange_class = getattr(ccxt, exchange_id, None)
        if exchange_class is None:
            raise ValueError(f"Unsupported exchange: {exchange_id}")

        self.exchange: ccxt.Exchange = exchange_class({
            "apiKey": api_key,
            "secret": api_secret,
            "enableRateLimit": True,
        })

        if testnet:
            self.exchange.set_sandbox_mode(True)
            logger.info("Exchange initialized in TESTNET/sandbox mode")
        else:
            logger.warning("Exchange initialized in LIVE mode")

        logger.info(
            "ExchangeExecutor ready: exchange=%s testnet=%s execution_enabled=%s",
            exchange_id, testnet, self.execution_enabled,
        )

    # ------------------------------------------------------------------
    # Market rules & validation
    # ------------------------------------------------------------------

    def _load_market_rules(self, symbol: str) -> dict:
        """Load market rules (min amount, precision) from exchange. Cached by CCXT."""
        try:
            if not self.exchange.markets:
                self.exchange.load_markets()
            market = self.exchange.market(symbol)
            limits = market.get("limits", {})
            precision = market.get("precision", {})
            return {
                "min_amount": float(limits.get("amount", {}).get("min", 0) or 0),
                "min_cost": float(limits.get("cost", {}).get("min", 0) or 0),
                "amount_precision": precision.get("amount", 8),
                "price_precision": precision.get("price", 8),
            }
        except Exception as exc:
            logger.warning("Could not load market rules for %s: %s", symbol, exc)
            return {"min_amount": 0, "min_cost": 0, "amount_precision": 8, "price_precision": 8}

    def _round_lot_size(self, units: float, symbol: str) -> float:
        """Round units to exchange's lot size precision."""
        try:
            return float(self.exchange.amount_to_precision(symbol, units))
        except Exception:
            return round(units, 8)

    def _validate_order(self, units: float, price: float, symbol: str) -> tuple[bool, str]:
        """Validate order against exchange minimum requirements."""
        rules = self._load_market_rules(symbol)
        if units < rules["min_amount"] and rules["min_amount"] > 0:
            return False, f"Units {units} below min amount {rules['min_amount']}"
        notional = units * price
        if notional < rules["min_cost"] and rules["min_cost"] > 0:
            return False, f"Notional ${notional:.2f} below min cost ${rules['min_cost']}"
        return True, ""

    def _place_order_with_retry(self, create_fn, *args, max_retries=3, **kwargs):
        """Retry order placement on NetworkError/RequestTimeout."""
        import time
        for attempt in range(max_retries):
            try:
                return create_fn(*args, **kwargs)
            except (ccxt.NetworkError, ccxt.RequestTimeout) as exc:
                if attempt < max_retries - 1:
                    wait = 2 ** attempt
                    logger.warning("Retry %d/%d for order: %s (waiting %ds)",
                                   attempt + 1, max_retries, exc, wait)
                    time.sleep(wait)
                else:
                    raise

    # ------------------------------------------------------------------
    # Order execution
    # ------------------------------------------------------------------

    def execute_signal(
        self, signal: Signal, position_size: PositionSize,
    ) -> ExecutionResult:
        """Place entry, stop-loss, and take-profit orders for a signal.

        If execution is disabled, logs what would have been placed and returns
        a dry-run result.
        """
        signal_id = f"{signal.symbol.replace('/', '')}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
        result = ExecutionResult(
            signal_id=signal_id,
            symbol=signal.symbol,
            direction=signal.direction,
        )

        # Round lot sizes to exchange precision
        units = self._round_lot_size(position_size.units, signal.symbol)

        # Validate minimum order size
        valid, reason = self._validate_order(units, signal.entry, signal.symbol)
        if not valid:
            result.status = "failed"
            result.error = reason
            return result

        # Pre-flight: order value check
        order_value = units * signal.entry
        if order_value > self.max_order_value:
            msg = (
                f"Order value ${order_value:,.2f} exceeds max "
                f"${self.max_order_value:,.2f} — rejected"
            )
            logger.warning(msg)
            result.status = "failed"
            result.error = msg
            return result

        # Compute partial sizes from the 40/35/25 split
        tp1_units = self._round_lot_size(units * PARTIAL_EXIT_RATIOS[0], signal.symbol)
        tp2_units = self._round_lot_size(units * PARTIAL_EXIT_RATIOS[1], signal.symbol)
        tp3_units = self._round_lot_size(units * PARTIAL_EXIT_RATIOS[2], signal.symbol)

        side = "buy" if signal.direction == "long" else "sell"
        tp_side = "sell" if signal.direction == "long" else "buy"

        # Dry-run mode
        if not self.execution_enabled:
            logger.info(
                "[DRY RUN] Would place %s limit @ $%s — %.6f units",
                side, signal.entry, position_size.units,
            )
            logger.info(
                "[DRY RUN] Would place SL %s @ $%s", tp_side, signal.stop_loss,
            )
            logger.info(
                "[DRY RUN] Would place TP1 %s @ $%s — %.6f units",
                tp_side, signal.tp1, tp1_units,
            )
            logger.info(
                "[DRY RUN] Would place TP2 %s @ $%s — %.6f units",
                tp_side, signal.tp2, tp2_units,
            )
            logger.info(
                "[DRY RUN] Would place TP3 %s @ $%s — %.6f units",
                tp_side, signal.tp3, tp3_units,
            )
            result.status = "dry_run"
            result.entry_order_id = "dry_run"
            result.sl_order_id = "dry_run"
            result.tp1_order_id = "dry_run"
            result.tp2_order_id = "dry_run"
            result.tp3_order_id = "dry_run"
            return result

        # --- Live execution ---
        try:
            # Entry order — limit (with retry)
            entry_order = self._place_order_with_retry(
                self.exchange.create_limit_order,
                signal.symbol, side, units, signal.entry,
            )
            result.entry_order_id = str(entry_order.get("id", ""))
            logger.info("Entry order placed: %s", result.entry_order_id)

            # Handle partial fills
            actual_fill = float(entry_order.get("filled", 0) or units)
            if actual_fill > 0 and actual_fill != units:
                logger.info("Partial fill: requested %.6f, filled %.6f", units, actual_fill)
                fill_ratio = actual_fill / units
                tp1_units = self._round_lot_size(tp1_units * fill_ratio, signal.symbol)
                tp2_units = self._round_lot_size(tp2_units * fill_ratio, signal.symbol)
                tp3_units = self._round_lot_size(tp3_units * fill_ratio, signal.symbol)
        except Exception as exc:
            logger.error("Failed to place entry order: %s", exc)
            result.status = "failed"
            result.error = f"Entry order failed: {exc}"
            return result

        # Stop-loss order (with retry)
        try:
            sl_order = self._place_order_with_retry(
                self.exchange.create_order,
                signal.symbol, "stop_market", tp_side,
                units, None,
                stopPrice=signal.stop_loss,
            )
            result.sl_order_id = str(sl_order.get("id", ""))
            logger.info("SL order placed: %s", result.sl_order_id)
        except Exception as exc:
            logger.error("Failed to place SL order: %s", exc)
            result.sl_order_id = None

        # Take-profit orders
        tp_levels = [
            ("tp1", signal.tp1, tp1_units),
            ("tp2", signal.tp2, tp2_units),
            ("tp3", signal.tp3, tp3_units),
        ]
        for tp_name, tp_price, tp_units in tp_levels:
            try:
                tp_order = self._place_order_with_retry(
                    self.exchange.create_limit_order,
                    signal.symbol, tp_side, tp_units, tp_price,
                )
                order_id = str(tp_order.get("id", ""))
                setattr(result, f"{tp_name}_order_id", order_id)
                logger.info("%s order placed: %s", tp_name.upper(), order_id)
            except Exception as exc:
                logger.error("Failed to place %s order: %s", tp_name.upper(), exc)

        result.status = "placed"
        return result

    # ------------------------------------------------------------------
    # Order management
    # ------------------------------------------------------------------

    def cancel_order(self, order_id: str, symbol: str) -> bool:
        """Cancel a single pending order. Returns True on success."""
        try:
            self.exchange.cancel_order(order_id, symbol)
            logger.info("Cancelled order %s on %s", order_id, symbol)
            return True
        except Exception as exc:
            logger.error("Failed to cancel order %s: %s", order_id, exc)
            return False

    def cancel_all_orders(self, symbol: str) -> int:
        """Cancel all open orders for a symbol. Returns count of cancelled."""
        try:
            orders = self.exchange.fetch_open_orders(symbol)
            cancelled = 0
            for order in orders:
                if self.cancel_order(order["id"], symbol):
                    cancelled += 1
            logger.info("Cancelled %d orders on %s", cancelled, symbol)
            return cancelled
        except Exception as exc:
            logger.error("Failed to cancel orders on %s: %s", symbol, exc)
            return 0

    def get_open_orders(self, symbol: str | None = None) -> list[dict]:
        """List open orders. If symbol is None, fetches across all symbols."""
        try:
            if symbol:
                return self.exchange.fetch_open_orders(symbol)
            # Fetch across all watched symbols
            all_orders: list[dict] = []
            for market_cfg in WATCHLIST.values():
                for sym in market_cfg["symbols"]:
                    try:
                        all_orders.extend(self.exchange.fetch_open_orders(sym))
                    except Exception:
                        pass
            return all_orders
        except Exception as exc:
            logger.error("Failed to fetch open orders: %s", exc)
            return []

    def get_position(self, symbol: str) -> dict | None:
        """Get current position for a symbol (futures/margin)."""
        try:
            positions = self.exchange.fetch_positions([symbol])
            for pos in positions:
                contracts = float(pos.get("contracts", 0) or 0)
                if pos["symbol"] == symbol and contracts != 0:
                    return pos
            return None
        except Exception as exc:
            logger.error("Failed to fetch position for %s: %s", symbol, exc)
            return None

    def close_position(self, symbol: str) -> bool:
        """Market-close an entire position (emergency use)."""
        try:
            position = self.get_position(symbol)
            if position is None:
                logger.info("No open position for %s", symbol)
                return True

            contracts = float(position.get("contracts", 0) or 0)
            pos_side = position.get("side", "")
            close_side = "sell" if pos_side == "long" else "buy"

            self.exchange.create_market_order(symbol, close_side, abs(contracts))
            logger.info("Position closed: %s %s %.6f", symbol, close_side, abs(contracts))
            return True
        except Exception as exc:
            logger.error("Failed to close position for %s: %s", symbol, exc)
            return False

    # ------------------------------------------------------------------
    # Emergency shutdown
    # ------------------------------------------------------------------

    def emergency_shutdown(self) -> dict:
        """Cancel ALL open orders and close ALL positions across ALL symbols.

        Returns a summary dict with results per symbol.
        """
        logger.warning("EMERGENCY SHUTDOWN initiated")
        summary: dict[str, dict] = {}

        all_symbols: list[str] = []
        for market_cfg in WATCHLIST.values():
            all_symbols.extend(market_cfg["symbols"])

        for symbol in all_symbols:
            sym_result: dict = {"orders_cancelled": 0, "position_closed": False, "errors": []}
            try:
                sym_result["orders_cancelled"] = self.cancel_all_orders(symbol)
            except Exception as exc:
                sym_result["errors"].append(f"cancel_orders: {exc}")

            try:
                sym_result["position_closed"] = self.close_position(symbol)
            except Exception as exc:
                sym_result["errors"].append(f"close_position: {exc}")

            summary[symbol] = sym_result
            if sym_result["orders_cancelled"] > 0 or sym_result["position_closed"]:
                logger.warning(
                    "Shutdown %s: cancelled=%d closed=%s",
                    symbol, sym_result["orders_cancelled"], sym_result["position_closed"],
                )

        logger.warning("EMERGENCY SHUTDOWN complete")
        return summary

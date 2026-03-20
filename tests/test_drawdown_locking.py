"""Tests for drawdown state file locking and concurrent access."""
import pytest
import json
import os
import threading
import tempfile
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import risk.drawdown as drawdown_mod
from risk.drawdown import DrawdownState, DrawdownGuard, GUARD_FILE


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_guard_file(tmp_path):
    """Temporarily redirect GUARD_FILE to a temp directory file."""
    original = drawdown_mod.GUARD_FILE
    tmp_file = str(tmp_path / "drawdown_state.json")
    drawdown_mod.GUARD_FILE = tmp_file
    yield tmp_file
    drawdown_mod.GUARD_FILE = original
    # Clean up lock/bak/tmp artefacts
    for suffix in (".lock", ".bak", ".tmp"):
        p = tmp_file + suffix
        if os.path.exists(p):
            os.remove(p)


# ---------------------------------------------------------------------------
# Test 1 -- save creates a .bak file
# ---------------------------------------------------------------------------

def test_save_creates_backup(tmp_guard_file):
    """Saving twice should produce a .bak with the first state."""
    state1 = DrawdownState(equity_peak=8000, current_equity=8000)
    drawdown_mod.GUARD_FILE = tmp_guard_file
    # Monkeypatch module-level path for save/load
    state1.save()

    state2 = DrawdownState(equity_peak=9000, current_equity=9000)
    state2.save()

    bak_path = tmp_guard_file + ".bak"
    assert os.path.exists(bak_path), ".bak file should exist after second save"

    with open(bak_path) as f:
        bak_data = json.load(f)
    assert bak_data["equity_peak"] == 8000, ".bak should contain the first state"


# ---------------------------------------------------------------------------
# Test 2 -- load handles corrupt JSON gracefully
# ---------------------------------------------------------------------------

def test_load_handles_corrupt_json(tmp_guard_file):
    """Loading from a file with invalid JSON returns default DrawdownState."""
    with open(tmp_guard_file, "w") as f:
        f.write("{not valid json!!!")

    state = DrawdownState.load()
    # Should return defaults, not crash
    assert state.equity_peak == 7500.0
    assert state.current_equity == 7500.0
    assert state.consecutive_losses == 0


# ---------------------------------------------------------------------------
# Test 3 -- concurrent record_trade_result
# ---------------------------------------------------------------------------

def test_concurrent_record_trade_result(tmp_guard_file):
    """10 threads each calling record_trade_result(10.0) should produce
    a final equity that equals the initial equity plus 100."""
    from datetime import date

    initial_equity = 5000.0
    initial_state = DrawdownState(
        equity_peak=initial_equity,
        current_equity=initial_equity,
        daily_pnl_date=date.today().isoformat(),  # prevent daily-reset race
    )
    initial_state.save()

    num_threads = 10
    pnl_per_thread = 10.0
    barrier = threading.Barrier(num_threads)
    errors = []

    def worker():
        try:
            barrier.wait(timeout=5)
            guard = DrawdownGuard()
            guard.record_trade_result(pnl_per_thread)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(num_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors, f"Worker errors: {errors}"

    final = DrawdownState.load()
    expected = initial_equity + num_threads * pnl_per_thread
    assert final.current_equity == pytest.approx(expected, abs=0.01), (
        f"Expected equity {expected}, got {final.current_equity}"
    )


# ---------------------------------------------------------------------------
# Test 4 -- atomic save survives concurrent reads
# ---------------------------------------------------------------------------

def test_atomic_save_survives_concurrent_reads(tmp_guard_file):
    """One thread saves repeatedly while others load -- no crashes."""
    initial_state = DrawdownState(equity_peak=7500, current_equity=7500)
    initial_state.save()

    stop = threading.Event()
    errors = []

    def writer():
        for i in range(50):
            try:
                s = DrawdownState(equity_peak=7500 + i, current_equity=7500 + i)
                s.save()
            except Exception as exc:
                errors.append(exc)

    def reader():
        while not stop.is_set():
            try:
                state = DrawdownState.load()
                # Sanity -- should always be a valid state
                assert state.equity_peak >= 7500
            except Exception as exc:
                errors.append(exc)

    readers = [threading.Thread(target=reader) for _ in range(4)]
    for r in readers:
        r.start()

    writer_thread = threading.Thread(target=writer)
    writer_thread.start()
    writer_thread.join(timeout=10)
    stop.set()
    for r in readers:
        r.join(timeout=5)

    assert not errors, f"Concurrent read/write errors: {errors}"


# ---------------------------------------------------------------------------
# Test 5 -- strategy tracker locking save/load round-trip
# ---------------------------------------------------------------------------

def test_strategy_tracker_locking_save_load(tmp_path):
    """Verify strategy_tracker save/load roundtrip works with locking."""
    from risk.strategy_tracker import StrategyTracker

    state_file = str(tmp_path / "strategy_state.json")
    tracker = StrategyTracker(state_file=state_file)
    tracker.record_trade("momentum", won=True, pnl_r=1.5)
    tracker.record_trade("momentum", won=False, pnl_r=-1.0)

    # Reload from disk
    tracker2 = StrategyTracker(state_file=state_file)
    stats = tracker2.get_stats("momentum")
    assert stats.total_trades == 2
    assert stats.wins == 1
    assert stats.losses == 1

    # Verify .bak was created (second save creates backup of first)
    assert os.path.exists(state_file + ".bak"), ".bak file should exist"


# ---------------------------------------------------------------------------
# Test 6 -- correlation cache locking
# ---------------------------------------------------------------------------

def test_correlation_cache_locking(tmp_path):
    """Verify correlation cache save/load roundtrip works with locking."""
    from utils.filelock import atomic_json_write, atomic_json_read
    import pandas as pd
    import time as _time

    tmp_cache = str(tmp_path / "correlation_cache.json")

    # Build a small synthetic correlation matrix
    symbols = ["BTC/USDT", "ETH/USDT"]
    matrix = pd.DataFrame(
        [[1.0, 0.85], [0.85, 1.0]],
        index=symbols,
        columns=symbols,
    )

    # Save via the locked writer
    data = {
        "timestamp": _time.time(),
        "symbols": symbols,
        "matrix": matrix.values.tolist(),
    }
    atomic_json_write(tmp_cache, data)

    # Read via the locked reader
    loaded = atomic_json_read(tmp_cache, default={})
    assert loaded["symbols"] == symbols
    assert loaded["matrix"][0][1] == pytest.approx(0.85)

    # Verify .bak is created on second write
    atomic_json_write(tmp_cache, data)
    assert os.path.exists(tmp_cache + ".bak"), ".bak should exist after second write"

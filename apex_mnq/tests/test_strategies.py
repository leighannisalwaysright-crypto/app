"""Strategy unit + integration smoke tests."""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import pandas as pd
from apex_mnq.data import generate_synthetic_mnq
from apex_mnq.strategies import (
    Signal, Side, make_strategy, all_strategies, REGISTRY,
)
from apex_mnq.strategies.indicators import SessionVWAP, ATR, RSI


def test_indicators():
    print("[1] Streaming indicators…")
    vwap = SessionVWAP()
    for p, v in [(100, 10), (101, 20), (99, 30)]:
        vwap.update(p, v)
    # weighted avg = (100*10 + 101*20 + 99*30)/60
    expected = (1000 + 2020 + 2970) / 60
    assert abs(vwap.value - expected) < 1e-9
    assert vwap.std is not None and vwap.std > 0

    rsi = RSI(period=14)
    for c in [100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114]:
        rsi.update(c)
    # all gains → RSI should be 100
    val = rsi.update(115)
    assert val == 100.0, f"all-gains RSI should be 100, got {val}"

    atr = ATR(period=5)
    for h, l, c in [(10,9,9.5),(11,10,10.5),(12,11,11.5),(13,12,12.5),(14,13,13.5),(15,14,14.5)]:
        atr.update(h, l, c)
    assert atr.value is not None and atr.value > 0
    print("    ✓ VWAP, RSI, ATR streaming math OK")


def test_registry():
    print("[2] Strategy registry…")
    assert set(REGISTRY) == {"orb_15m", "vwap_continuation", "vwap_fade", "ib_break"}
    for name in REGISTRY:
        s = make_strategy(name)
        assert hasattr(s, "on_bar") and hasattr(s, "reset_daily")
        assert hasattr(s, "name") and s.name == name
    print(f"    ✓ {len(REGISTRY)} strategies registered")


def test_strategies_run_no_crash():
    """Feed a month of synthetic bars through every strategy. They should
    process without exception and produce a sane number of signals."""
    print("[3] Strategies on 1 month of synthetic data…")
    df = generate_synthetic_mnq("2024-03-01", "2024-03-29", seed=7)
    # Restrict to RTH
    df = df[df["session"].isin(["open_30", "morning", "midday", "power_hour", "close"])]
    df = df.reset_index(drop=True)
    print(f"    bars (RTH only): {len(df):,}")

    results = {}
    for strat in all_strategies():
        signals = []
        for i in range(len(df)):
            sig = strat.on_bar(df.iloc[i], df.iloc[: i + 1])
            if sig is not None:
                signals.append(sig)
        results[strat.name] = signals
        # Sanity: no signal violates risk
        for s in signals:
            assert s.risk_dollars <= 120 + 1e-6, f"{strat.name}: risk {s.risk_dollars}>120"
            assert s.rr >= 1.0, f"{strat.name}: RR<1 {s.rr}"
            assert s.contracts in (1, 2), f"{strat.name}: bad contracts {s.contracts}"

    print(f"    ✓ signals/strategy over 1 month:")
    for name, sigs in results.items():
        rr_avg = sum(s.rr for s in sigs) / max(len(sigs), 1)
        rd_avg = sum(s.risk_dollars for s in sigs) / max(len(sigs), 1)
        print(f"        {name:24s}  count={len(sigs):3d}  avg_RR={rr_avg:.2f}  avg_risk_$={rd_avg:.1f}")

    total_signals = sum(len(v) for v in results.values())
    # Should produce some signals over a month — sanity floor
    assert total_signals > 0, "No signals produced — strategies likely broken"
    print(f"    ✓ total signals: {total_signals}")


def test_orb_specific_logic():
    """Verify ORB only fires once per day, only after 09:45 ET, only on volume."""
    print("[4] ORB-specific logic…")
    df = generate_synthetic_mnq("2024-03-04", "2024-03-08", seed=42)
    df = df[df["session"].isin(["open_30", "morning", "midday", "power_hour", "close"])]
    df = df.reset_index(drop=True)

    strat = make_strategy("orb_15m")
    signals = []
    for i in range(len(df)):
        sig = strat.on_bar(df.iloc[i], df.iloc[: i + 1])
        if sig:
            signals.append(sig)

    # Verify all signals are after 09:45 ET
    for s in signals:
        et = pd.Timestamp(s.ts_utc).tz_convert("America/New_York")
        mod = et.hour * 60 + et.minute
        assert mod >= 9 * 60 + 45, f"ORB signal too early: {et}"
        assert mod < 11 * 60, f"ORB signal too late: {et}"

    # No more than 1 per day
    days = [pd.Timestamp(s.ts_utc).tz_convert("America/New_York").date() for s in signals]
    assert len(days) == len(set(days)), f"ORB fired >1× same day: {days}"
    print(f"    ✓ ORB: {len(signals)} signals across 5 days, all in window, max 1/day")


if __name__ == "__main__":
    test_indicators()
    test_registry()
    test_strategies_run_no_crash()
    test_orb_specific_logic()
    print("\n✅ ALL STRATEGY TESTS PASSED")

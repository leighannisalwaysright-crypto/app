"""Smoke test for the data pipeline. Runnable standalone.

    cd /app/apex_mnq && python -m tests.test_data_pipeline
"""
from __future__ import annotations
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT.parent))

import pandas as pd
from apex_mnq.data import (
    generate_synthetic_mnq, save_mnq, load_mnq,
    NewsCalendar, NewsEvent, BAR_COLUMNS,
)
from apex_mnq.data.session_tagger import tag_session, tag_sessions_df
from apex_mnq.data.mnq_loader import resample_bars
from datetime import datetime, timezone, timedelta


def test_session_tagger():
    print("[1] Testing session tagger…")
    # 09:30 ET on a Wednesday → 'open_30'
    wed_930 = pd.Timestamp("2024-03-13 13:30:00", tz="UTC")  # 09:30 ET (EDT)
    # Wait — 09:30 EDT = 13:30 UTC. Mar 13 2024 is EDT (DST already on).
    s = tag_session(wed_930)
    assert s == "open_30", f"expected open_30, got {s}"

    # 12:30 ET Wednesday → 'midday'
    wed_1230 = pd.Timestamp("2024-03-13 16:30:00", tz="UTC")
    s = tag_session(wed_1230)
    assert s == "midday", f"expected midday, got {s}"

    # Saturday → 'closed'
    sat = pd.Timestamp("2024-03-16 15:00:00", tz="UTC")
    s = tag_session(sat)
    assert s == "closed", f"expected closed, got {s}"

    # 17:30 ET Mon → 'closed' (CME daily break)
    mon_1730 = pd.Timestamp("2024-03-11 21:30:00", tz="UTC")
    s = tag_session(mon_1730)
    assert s == "closed", f"expected closed, got {s}"
    print("    ✓ session tagger OK")


def test_synthetic_and_persistence():
    print("[2] Generating synthetic MNQ data (Jan 2024)…")
    df = generate_synthetic_mnq("2024-01-02", "2024-01-31")
    assert not df.empty
    assert list(df.columns) == BAR_COLUMNS
    assert df["close"].between(15000, 25000).all(), "prices wildly out of range"
    assert (df["high"] >= df["close"]).all()
    assert (df["high"] >= df["open"]).all()
    assert (df["low"] <= df["close"]).all()
    assert (df["low"] <= df["open"]).all()
    assert (df["volume"] > 0).all()
    assert "closed" not in df["session"].unique()
    print(f"    ✓ generated {len(df):,} bars")
    print(f"    ✓ session counts: {df['session'].value_counts().to_dict()}")

    print("[3] Save → load round-trip…")
    test_path = Path("/app/apex_mnq/data/store/mnq_1m_test.parquet")
    save_mnq(df, test_path)
    df2 = load_mnq(path=test_path)
    assert len(df2) == len(df)
    df2_rth = load_mnq(path=test_path, rth_only=True)
    rth_sessions = {"open_30", "morning", "midday", "power_hour", "close"}
    assert set(df2_rth["session"].unique()).issubset(rth_sessions)
    print(f"    ✓ round-trip OK. RTH bars: {len(df2_rth):,} / total {len(df2):,}")


def test_resample():
    print("[4] Resample 1m → 5m / 15m…")
    df_1m = generate_synthetic_mnq("2024-01-02", "2024-01-05")
    df_5m = resample_bars(df_1m, "5min")
    df_15m = resample_bars(df_1m, "15min")
    assert len(df_5m) > 0 and len(df_15m) > 0
    assert len(df_5m) < len(df_1m) / 4  # roughly 1/5
    assert len(df_15m) < len(df_5m) / 2
    print(f"    ✓ 1m={len(df_1m):,}  5m={len(df_5m):,}  15m={len(df_15m):,}")


def test_news_calendar_blocking():
    print("[5] News calendar block windows…")
    ev = NewsEvent(
        ts_utc=datetime(2024, 3, 13, 12, 30, tzinfo=timezone.utc),
        title="Core CPI m/m",
    )
    cal = NewsCalendar(events=[ev], fail_closed=False)

    # exactly at event → blocked
    blocked, reason = cal.is_blocked(ev.ts_utc)
    assert blocked, f"expected blocked, reason: {reason}"

    # 1 min before → blocked
    blocked, _ = cal.is_blocked(ev.ts_utc - timedelta(minutes=1))
    assert blocked

    # 3 min after → not blocked
    blocked, _ = cal.is_blocked(ev.ts_utc + timedelta(minutes=3))
    assert not blocked

    # fail-closed empty calendar → blocks everything
    cal2 = NewsCalendar.empty(fail_closed=True)
    blocked, reason = cal2.is_blocked(datetime.now(timezone.utc))
    assert blocked and "fail-closed" in reason
    print("    ✓ news blocking logic OK (fail-closed verified)")


def test_fomc_blackout():
    print("[6] FOMC blackout window…")
    fomc = NewsEvent(
        ts_utc=datetime(2024, 3, 20, 18, 0, tzinfo=timezone.utc),   # 14:00 ET = FOMC statement
        title="FOMC Statement",
    )
    cal = NewsCalendar(events=[fomc], fail_closed=False)

    # 14:30 ET same day → blocked by FOMC blackout
    blackout = datetime(2024, 3, 20, 18, 30, tzinfo=timezone.utc)
    blocked, reason = cal.is_blocked(blackout)
    assert blocked and "FOMC blackout" in reason, f"reason was: {reason}"
    print("    ✓ FOMC blackout OK")


if __name__ == "__main__":
    test_session_tagger()
    test_synthetic_and_persistence()
    test_resample()
    test_news_calendar_blocking()
    test_fomc_blackout()
    print("\n✅ ALL DATA-PIPELINE SMOKE TESTS PASSED")

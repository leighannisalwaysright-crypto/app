"""Smoke test for the LLM trade filter — small data slice first to verify."""
from __future__ import annotations
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apex_mnq.data import load_mnq
from apex_mnq.strategies import VWAPContinuationStrategy
from apex_mnq.llm import LLMTradeFilter, reset_stats, get_stats
from apex_mnq.backtest import run_backtest, ApexAccount


def test_filter_smoke():
    print("[1] Loading 5 trading days of RTH MNQ…")
    bars = load_mnq("2024-06-03", "2024-06-08", rth_only=True).reset_index(drop=True)
    print(f"    {len(bars):,} bars loaded")
    base = VWAPContinuationStrategy()
    filt = LLMTradeFilter(base, min_confidence=0.7, use_cache=True)
    reset_stats()
    print("[2] Running backtest with LLM filter (this calls Claude per signal)…")
    t0 = time.time()
    res = run_backtest(bars, filt, account=ApexAccount())
    elapsed = time.time() - t0
    print(f"    completed in {elapsed:.1f}s")
    print(f"    base signals: {filt.kept + filt.skipped}  kept: {filt.kept}  skipped: {filt.skipped}")
    print(f"    LLM stats: {filt.summary()}")
    stats = res.stats()
    print(f"\n[3] Backtest results (1 week, filtered):")
    print(f"    trades:     {stats.get('trades', 0)}")
    if stats.get("trades", 0):
        print(f"    win rate:   {stats['win_rate']*100:.1f}%")
        print(f"    PF:         {stats['profit_factor']:.2f}")
        print(f"    net P&L:    ${stats['total_net']:.2f}")
    print(f"\nSample decisions:")
    for d in filt.decisions_log[:5]:
        print(f"    {d['ts']}  {d['side']:5s}  take={d['take']}  conf={d['confidence']:.2f}  '{d['reasoning'][:60]}'")


if __name__ == "__main__":
    test_filter_smoke()

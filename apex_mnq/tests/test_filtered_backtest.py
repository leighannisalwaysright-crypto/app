"""30-day Apex eval simulation with LLM-filtered VWAP continuation strategy."""
from __future__ import annotations
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apex_mnq.data import load_mnq
from apex_mnq.strategies import VWAPContinuationStrategy
from apex_mnq.llm import LLMTradeFilter, reset_stats
from apex_mnq.backtest import run_backtest, ApexAccount


def run_filtered_eval(start: str, end: str, min_conf: float = 0.7):
    print(f"\n══ FILTERED EVAL SIM: {start} → {end}, min_conf={min_conf} ══")
    bars = load_mnq(start, end, rth_only=True).reset_index(drop=True)
    print(f"  bars: {len(bars):,}")
    base = VWAPContinuationStrategy()
    filt = LLMTradeFilter(base, min_confidence=min_conf, use_cache=True)
    reset_stats()
    t0 = time.time()
    res = run_backtest(bars, filt, account=ApexAccount())
    elapsed = time.time() - t0
    stats = res.stats()
    s = filt.summary()
    print(f"  elapsed:       {elapsed:.1f}s")
    print(f"  base signals:  {s['signals_seen']}")
    print(f"  llm kept:      {s['kept']} ({s['take_rate']*100:.1f}% take rate)")
    print(f"  llm skipped:   {s['skipped']}")
    print(f"  llm calls:     {s['llm_calls']}  cache_hits: {s['llm_cache_hits']}")
    print(f"  trades:        {stats.get('trades', 0)}")
    if stats.get("trades", 0):
        print(f"  win rate:      {stats['win_rate']*100:.1f}%")
        print(f"  profit factor: {stats['profit_factor']:.2f}")
        print(f"  expectancy:    ${stats['expectancy']:.2f}")
        print(f"  total net:     ${stats['total_net']:.2f}")
        print(f"  peak equity:   ${res.peak_equity:.2f}")
        print(f"  dd bust:       {res.dd_breached}")
        print(f"  target hit:    {res.profit_target_hit}")

    # Show first 10 TAKE decisions
    takes = [d for d in filt.decisions_log if d["take"]]
    print(f"\n  Sample TAKES ({len(takes)} total):")
    for d in takes[:10]:
        print(f"    {d['ts']}  {d['side']:5s}  conf={d['confidence']:.2f}  '{d['reasoning'][:75]}'")

    return res, filt


if __name__ == "__main__":
    # 1 month test - Sep 2024 (was the best window pre-LLM)
    run_filtered_eval("2024-09-03", "2024-10-04", min_conf=0.7)

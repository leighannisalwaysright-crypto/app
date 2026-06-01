"""Multi-month filtered backtest at min_conf=0.6 — broader statistical view."""
from __future__ import annotations
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apex_mnq.data import load_mnq
from apex_mnq.strategies import VWAPContinuationStrategy
from apex_mnq.llm import LLMTradeFilter, reset_stats
from apex_mnq.backtest import run_backtest, ApexAccount


WINDOWS = [
    ("2024-02-01", "2024-03-01"),
    ("2024-04-01", "2024-05-01"),
    ("2024-06-01", "2024-07-01"),
    ("2024-08-01", "2024-09-01"),
    ("2024-09-03", "2024-10-04"),   # best historical window
    ("2024-11-01", "2024-12-01"),
    ("2025-01-02", "2025-02-01"),
    ("2025-03-01", "2025-04-01"),
    ("2025-06-01", "2025-07-01"),
    ("2025-09-01", "2025-10-01"),
]


def run_one(start: str, end: str, min_conf: float):
    bars = load_mnq(start, end, rth_only=True).reset_index(drop=True)
    base = VWAPContinuationStrategy()
    filt = LLMTradeFilter(base, min_confidence=min_conf, use_cache=True)
    reset_stats()
    res = run_backtest(bars, filt, account=ApexAccount())
    stats = res.stats()
    s = filt.summary()
    return {
        "start": start, "end": end,
        "signals": s["signals_seen"], "kept": s["kept"],
        "take_rate": s["take_rate"],
        "trades": stats.get("trades", 0),
        "win_rate": stats.get("win_rate", 0),
        "pf": stats.get("profit_factor", 0),
        "expectancy": stats.get("expectancy", 0),
        "net": stats.get("total_net", 0),
        "peak": res.peak_equity,
        "dd_bust": res.dd_breached,
        "pass": res.profit_target_hit,
    }


if __name__ == "__main__":
    min_conf = float(sys.argv[1]) if len(sys.argv) > 1 else 0.6
    print(f"\n══ MULTI-WINDOW BACKTEST  min_conf={min_conf} ══\n")
    print(f"{'window':24s}  {'sig':>4s} {'kept':>4s} {'tr':>3s} {'win%':>5s} "
          f"{'PF':>5s} {'$/tr':>8s} {'net':>9s} {'peak':>7s} {'pass':>5s}")
    print("─" * 90)
    totals = {"net": 0, "trades": 0, "pass": 0, "bust": 0, "windows": 0}
    t0 = time.time()
    for s, e in WINDOWS:
        try:
            r = run_one(s, e, min_conf)
            totals["net"] += r["net"]
            totals["trades"] += r["trades"]
            totals["pass"] += 1 if r["pass"] else 0
            totals["bust"] += 1 if r["dd_bust"] else 0
            totals["windows"] += 1
            print(f"{r['start']}→{r['end'][5:]:6s}  {r['signals']:>4d} {r['kept']:>4d} "
                  f"{r['trades']:>3d} {r['win_rate']*100:>4.1f}% "
                  f"{r['pf']:>5.2f} ${r['expectancy']:>6.2f} "
                  f"${r['net']:>7.2f} ${r['peak']:>6.2f}  "
                  f"{'YES' if r['pass'] else 'BUST' if r['dd_bust'] else 'NO'}")
        except Exception as ex:
            print(f"{s}: ERROR {ex}")
    elapsed = time.time() - t0
    print("─" * 90)
    print(f"Windows: {totals['windows']}  Total net: ${totals['net']:.2f}  "
          f"Total trades: {totals['trades']}  "
          f"PASS: {totals['pass']}  BUST: {totals['bust']}")
    print(f"Total runtime: {elapsed/60:.1f} min")

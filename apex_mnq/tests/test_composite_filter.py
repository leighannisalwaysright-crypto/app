"""Multi-window backtest with composite (ORB + VWAP-cont + IB-break) + LLM filter v2.

Confidence-scaled position sizing:
  0.70-0.79 → 1c, 0.80-0.89 → 2c, 0.90+ → 2c + 2.5R target.
"""
from __future__ import annotations
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apex_mnq.data import load_mnq
from apex_mnq.llm import LLMTradeFilterV2, build_default_composite, reset_stats
from apex_mnq.backtest import run_backtest, ApexAccount


WINDOWS = [
    ("2024-02-01", "2024-03-01"),
    ("2024-04-01", "2024-05-01"),
    ("2024-06-01", "2024-07-01"),
    ("2024-08-01", "2024-09-01"),
    ("2024-09-03", "2024-10-04"),
    ("2024-11-01", "2024-12-01"),
    ("2025-01-02", "2025-02-01"),
    ("2025-03-01", "2025-04-01"),
    ("2025-06-01", "2025-07-01"),
    ("2025-09-01", "2025-10-01"),
]


def run_one(start: str, end: str, min_conf: float):
    bars = load_mnq(start, end, rth_only=True).reset_index(drop=True)
    composite = build_default_composite()
    filt = LLMTradeFilterV2(composite, min_confidence=min_conf, use_cache=True)
    reset_stats()
    res = run_backtest(bars, filt, account=ApexAccount())
    stats = res.stats()
    s = filt.summary()
    return res, stats, s


def main():
    min_conf = float(sys.argv[1]) if len(sys.argv) > 1 else 0.7
    print(f"\n══ COMPOSITE+LLM v2  min_conf={min_conf} ══\n")
    print(f"{'window':24s}  {'sig':>4s} {'kept':>4s} {'sizes':>11s} "
          f"{'tr':>3s} {'win%':>5s} {'PF':>5s} {'net':>9s} {'peak':>7s} {'result':>7s}")
    print("─" * 105)
    totals = {"net": 0, "trades": 0, "pass": 0, "bust": 0, "windows": 0}
    t0 = time.time()
    for s, e in WINDOWS:
        try:
            res, stats, summary = run_one(s, e, min_conf)
            sb = summary["size_breakdown"]
            sizes = f"{sb['1c']}/{sb['2c']}/{sb['2c_wide']}"
            net = stats.get("total_net", 0)
            wr = stats.get("win_rate", 0)
            pf = stats.get("profit_factor", 0)
            result = "PASS" if res.profit_target_hit else "BUST" if res.dd_breached else "—"
            print(f"{s}→{e[5:]:6s}  {summary['signals_seen']:>4d} {summary['kept']:>4d} "
                  f"{sizes:>11s} {stats.get('trades',0):>3d} {wr*100:>4.1f}% "
                  f"{pf:>5.2f} ${net:>7.2f} ${res.peak_equity:>6.2f}  {result:>5s}")
            totals["net"] += net
            totals["trades"] += stats.get("trades", 0)
            totals["pass"] += 1 if res.profit_target_hit else 0
            totals["bust"] += 1 if res.dd_breached else 0
            totals["windows"] += 1
        except Exception as ex:
            print(f"{s}: ERROR {ex}")
            import traceback; traceback.print_exc()
    elapsed = time.time() - t0
    print("─" * 105)
    print(f"Windows: {totals['windows']}  Total net: ${totals['net']:.2f}  "
          f"Avg/window: ${totals['net']/max(totals['windows'],1):.2f}  "
          f"Trades: {totals['trades']}  PASS: {totals['pass']}  BUST: {totals['bust']}")
    print(f"Runtime: {elapsed/60:.1f} min")


if __name__ == "__main__":
    main()

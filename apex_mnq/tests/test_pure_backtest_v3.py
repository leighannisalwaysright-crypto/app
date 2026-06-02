"""Pure (no-LLM) backtest of the v3 strategies (after pattern fixes) across all data."""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apex_mnq.data import load_mnq
from apex_mnq.strategies import all_strategies, make_strategy
from apex_mnq.backtest import run_backtest, ApexAccount


WINDOWS = [
    ("2022-01-03", "2022-12-31"),
    ("2023-01-03", "2023-12-31"),
    ("2024-01-02", "2024-12-31"),
    ("2025-01-02", "2025-12-31"),
]


def run_pure(start, end):
    bars = load_mnq(start, end, rth_only=True).reset_index(drop=True)
    from apex_mnq.strategies import VWAPContinuationStrategy
    strat = VWAPContinuationStrategy()
    acct = ApexAccount(mode="eod")
    res = run_backtest(bars, strat, account=acct)
    stats = res.stats()
    return {"trades": stats.get("trades", 0),
            "win_rate": stats.get("win_rate", 0),
            "pf": stats.get("profit_factor", 0),
            "net": stats.get("total_net", 0),
            "expectancy": stats.get("expectancy", 0),
            "peak": res.peak_equity,
            "dd_bust": res.dd_breached,
            "target_hit": res.profit_target_hit}, len(bars)


if __name__ == "__main__":
    print(f"\n{'YEAR':5s} {'TRADES':>6s} {'WIN%':>6s} {'PF':>6s} {'EXP$':>7s} {'NET$':>9s} {'PEAK':>7s}")
    print("─" * 60)
    grand_total = 0
    grand_trades = 0
    for s, e in WINDOWS:
        r, nbars = run_pure(s, e)
        year = s[:4]
        print(f"{year:5s} {r['trades']:>6d} {r['win_rate']*100:>5.1f}% "
              f"{r['pf']:>6.2f} ${r['expectancy']:>5.2f} ${r['net']:>7.2f} ${r['peak']:>6.0f}")
        grand_total += r['net']
        grand_trades += r['trades']
    print("─" * 60)
    print(f"TOTAL: ${grand_total:.2f} across {grand_trades} trades  "
          f"(avg ${grand_total/max(grand_trades,1):.2f}/trade)")

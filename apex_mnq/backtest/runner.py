"""Multi-strategy backtest runner with Apex-pass simulation report."""
from __future__ import annotations
import argparse
from pathlib import Path
from typing import Optional, List
import pandas as pd

from apex_mnq.data import load_mnq
from apex_mnq.strategies import all_strategies, make_strategy, REGISTRY
from apex_mnq.backtest.engine import run_backtest, ApexAccount, BacktestResult


def run_all_strategies(
    start: str,
    end: str,
    strategies: Optional[List[str]] = None,
) -> dict:
    bars = load_mnq(start=start, end=end, rth_only=True)
    print(f"Loaded {len(bars):,} RTH bars from {start} to {end}")
    if bars.empty:
        return {}

    names = strategies or list(REGISTRY.keys())
    results = {}
    for name in names:
        strat = make_strategy(name)
        acct = ApexAccount()
        res = run_backtest(bars, strat, account=acct)
        results[name] = (res, acct)
        s = res.stats()
        print(f"\n── {name} ──")
        print(f"   trades:       {s.get('trades', 0)}")
        if s.get("trades", 0):
            print(f"   win rate:     {s['win_rate']*100:.1f}%")
            print(f"   profit factor:{s['profit_factor']:.2f}")
            print(f"   expectancy:   ${s['expectancy']:.2f}/trade")
            print(f"   total net:    ${s['total_net']:.2f}")
            print(f"   avg win/loss: ${s['avg_win']:.2f} / -${s['avg_loss']:.2f}")
            print(f"   peak equity:  ${acct.peak_equity:.2f}")
            print(f"   dd bust:      {res.dd_breached}")
            print(f"   target hit:   {res.profit_target_hit}"
                  f"{f' @ {res.profit_target_ts.date()}' if res.profit_target_hit else ''}")
    return results


def run_combined(start: str, end: str) -> tuple:
    """Run all strategies on the same equity curve (shared account)."""
    bars = load_mnq(start=start, end=end, rth_only=True)
    print(f"\n══ COMBINED RUN: all strategies, shared Apex account ══")
    print(f"Loaded {len(bars):,} RTH bars")
    strats = all_strategies()
    acct = ApexAccount()
    combined = BacktestResult()
    bars = bars.reset_index(drop=True)
    et = bars["ts_utc"].dt.tz_convert("America/New_York")
    day_col = et.dt.date

    # Composite strategy that polls each underlying and returns the first signal
    class CompositeStrategy:
        name = "composite"
        def __init__(self, strats):
            self.strats = strats
        def reset_daily(self, day):
            for s in self.strats:
                s.reset_daily(day)
        def on_bar(self, bar, history):
            for s in self.strats:
                sig = s.on_bar(bar, history)
                if sig is not None:
                    return sig
            return None

    composite = CompositeStrategy(strats)
    result = run_backtest(bars, composite, account=acct)
    stats = result.stats()
    print(f"\n── COMBINED ──")
    print(f"   trades:        {stats.get('trades', 0)}")
    if stats.get("trades", 0):
        print(f"   win rate:      {stats['win_rate']*100:.1f}%")
        print(f"   profit factor: {stats['profit_factor']:.2f}")
        print(f"   expectancy:    ${stats['expectancy']:.2f}/trade")
        print(f"   total net:     ${stats['total_net']:.2f}")
        print(f"   peak equity:   ${acct.peak_equity:.2f}")
        print(f"   dd bust:       {result.dd_breached}")
        print(f"   target hit:    {result.profit_target_hit}")
        if result.profit_target_hit:
            print(f"   days to $3K:   {len(result.daily_pnl)}")
    return result, acct


def apex_pass_simulation(start: str, end: str, n_evals: int = 12) -> None:
    """Simulate buying N evals across the date range, starting at month intervals.
    For each window, run the composite for up to 30 calendar days and report
    pass/bust/timeout.
    """
    bars = load_mnq(start=start, end=end, rth_only=True)
    bars = bars.reset_index(drop=True)
    bars["day"] = bars["ts_utc"].dt.tz_convert("America/New_York").dt.date

    all_days = sorted(bars["day"].unique())
    print(f"\n══ APEX PASS SIMULATION: rolling 30-day evals ══")
    print(f"Available trading days: {len(all_days)} ({all_days[0]} → {all_days[-1]})")

    passes = 0
    busts = 0
    timeouts = 0
    days_to_pass = []

    # Start an eval every ~21 trading days
    starts = [all_days[i] for i in range(0, len(all_days) - 30, 21)][:n_evals]
    for start_day in starts:
        window_days = [d for d in all_days if d >= start_day][:30]
        if len(window_days) < 5:
            continue
        window_bars = bars[bars["day"].isin(window_days)].copy()

        # Fresh strategies + account
        strats = all_strategies()
        class Composite:
            name = "composite"
            def reset_daily(self, day):
                for s in strats: s.reset_daily(day)
            def on_bar(self, bar, history):
                for s in strats:
                    sig = s.on_bar(bar, history)
                    if sig: return sig
                return None
        acct = ApexAccount()
        res = run_backtest(window_bars, Composite(), account=acct)

        if res.dd_breached:
            outcome = "BUST"
            busts += 1
        elif res.profit_target_hit:
            outcome = "PASS"
            passes += 1
            days_to_pass.append(len(res.daily_pnl))
        else:
            outcome = "TIMEOUT"
            timeouts += 1

        print(f"   eval starting {start_day}: {outcome:7s}  "
              f"trades={len(res.trades):3d}  net=${res.total_net:7.2f}  "
              f"peak=${acct.peak_equity:7.2f}")

    total = passes + busts + timeouts
    print(f"\nSUMMARY: {passes}/{total} PASS  |  {busts}/{total} BUST  |  {timeouts}/{total} TIMEOUT")
    if days_to_pass:
        print(f"Avg days to pass: {sum(days_to_pass)/len(days_to_pass):.1f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2024-01-02")
    ap.add_argument("--end", default="2025-12-31")
    ap.add_argument("--mode", choices=["per_strategy", "combined", "apex_sim"],
                    default="apex_sim")
    args = ap.parse_args()
    if args.mode == "per_strategy":
        run_all_strategies(args.start, args.end)
    elif args.mode == "combined":
        run_combined(args.start, args.end)
    else:
        run_all_strategies(args.start, args.end)
        run_combined(args.start, args.end)
        apex_pass_simulation(args.start, args.end)


if __name__ == "__main__":
    main()

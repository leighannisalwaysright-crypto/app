"""
Opening Range Breakout (ORB) strategy — 15-minute opening range variant.

RULES (mechanical):
  1. Mark high/low of first 15 minutes of RTH (09:30–09:44 ET).
  2. After 09:45 ET, trigger on first 1-min bar that CLOSES outside the OR
     AND whose volume > 1.5× the rolling 20-bar volume average.
  3. Long: close > OR high → enter at close, stop = OR low, target = entry + (OR range × 1.5)
     Short: mirror.
  4. Only ONE ORB trade per day. No re-entry on the same break.
  5. Stop trying after 11:00 ET (window closed).
  6. Skip if OR range < 8 ticks or > 50 ticks (no edge in too-tight or too-wild opens).
"""
from __future__ import annotations
from datetime import datetime
from typing import Optional
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE
from .base import Signal, Side, StrategyState, round_to_tick
from .indicators import RollingVolMean


class ORBStrategy:
    name = "orb_15m"
    OR_WINDOW_MIN = 15
    MIN_OR_TICKS = 8
    MAX_OR_TICKS = 50
    VOL_MULTIPLIER = 1.5
    RR = 1.5
    CUTOFF_ET_MINUTE = 11 * 60   # no triggers after 11:00 ET
    MAX_CONTRACTS = 2

    def __init__(self) -> None:
        self.state = StrategyState()
        self.vol_avg = RollingVolMean(window=20)

    def reset_daily(self, day: datetime) -> None:
        self.state = StrategyState(day=day)
        self.vol_avg = RollingVolMean(window=20)

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        # Update rolling volume on every bar
        self.vol_avg.update(int(bar["volume"]))

        # Day boundary detection
        bar_day = bar["ts_utc"].tz_convert("America/New_York").date()
        if self.state.day != bar_day:
            self.reset_daily(bar_day)
            self.vol_avg.update(int(bar["volume"]))

        # Only consider RTH bars
        if bar["session"] not in ("open_30", "morning"):
            return None

        et = bar["ts_utc"].tz_convert("America/New_York")
        mod = et.hour * 60 + et.minute

        # Build OR during 09:30 – 09:44 inclusive
        if 9 * 60 + 30 <= mod < 9 * 60 + 30 + self.OR_WINDOW_MIN:
            if self.state.or_high is None:
                self.state.or_high = float(bar["high"])
                self.state.or_low = float(bar["low"])
            else:
                self.state.or_high = max(self.state.or_high, float(bar["high"]))
                self.state.or_low = min(self.state.or_low, float(bar["low"]))
            return None

        # OR established at 09:45
        if not self.state.or_established and mod >= 9 * 60 + 30 + self.OR_WINDOW_MIN:
            if self.state.or_high is None or self.state.or_low is None:
                return None
            or_ticks = int(round((self.state.or_high - self.state.or_low) / MNQ_TICK_SIZE))
            self.state.extras["or_ticks"] = or_ticks
            self.state.or_established = (
                self.MIN_OR_TICKS <= or_ticks <= self.MAX_OR_TICKS
            )

        if not self.state.or_established:
            return None
        if self.state.trades_today >= 1:
            return None
        if mod >= self.CUTOFF_ET_MINUTE:
            return None

        # Volume confirmation
        vol_ok = bar["volume"] >= self.VOL_MULTIPLIER * self.vol_avg.update(0) if False else True
        # the .update(0) above would corrupt state; recompute clean:
        avg_vol = self.vol_avg._sum / max(len(self.vol_avg._buf), 1)
        vol_ok = bar["volume"] >= self.VOL_MULTIPLIER * avg_vol

        or_range = self.state.or_high - self.state.or_low
        side: Optional[Side] = None
        entry = float(bar["close"])

        if bar["close"] > self.state.or_high and vol_ok:
            side = Side.LONG
            stop = round_to_tick(self.state.or_low)
            target = round_to_tick(entry + or_range * self.RR)
        elif bar["close"] < self.state.or_low and vol_ok:
            side = Side.SHORT
            stop = round_to_tick(self.state.or_high)
            target = round_to_tick(entry - or_range * self.RR)
        else:
            return None

        # Risk sizing: max risk $120 per compliance
        risk_ticks = int(round(abs(entry - stop) / MNQ_TICK_SIZE))
        if risk_ticks <= 0:
            return None
        # Choose contracts so risk_dollars <= 120
        max_contracts_by_risk = max(1, int(120 / (risk_ticks * 0.50)))
        contracts = min(self.MAX_CONTRACTS, max_contracts_by_risk)
        if contracts < 1:
            return None

        self.state.trades_today += 1
        return Signal(
            ts_utc=bar["ts_utc"].to_pydatetime(),
            strategy=self.name,
            side=side,
            entry_price=round_to_tick(entry),
            stop_price=stop,
            target_price=target,
            contracts=contracts,
            rationale=f"ORB break {side.value}, or_range={risk_ticks}t, vol_x={bar['volume']/max(avg_vol,1):.2f}",
            confidence=0.7,
        )

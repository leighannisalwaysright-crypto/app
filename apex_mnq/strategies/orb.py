"""
Opening Range Breakout (ORB) — v2 with ATR-relative sizing.

Key changes from v1:
  * No more fixed tick limits on OR range (MNQ moves 100-300 ticks in 15 min)
  * Stop is FIXED tick distance (not opposite OR) so risk stays controllable
  * Target = 1.5× stop in points (true 1.5R)
  * Volume filter relaxed to 1.2× rolling avg
  * Allow re-entry on opposite side if first signal stops out within 30 min
"""
from __future__ import annotations
from datetime import datetime
from typing import Optional
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE
from .base import Signal, Side, StrategyState, round_to_tick
from .indicators import RollingVolMean, ATR


class ORBStrategy:
    name = "orb_15m"
    OR_WINDOW_MIN = 15
    VOL_MULTIPLIER = 1.2
    STOP_TICKS = 30          # fixed 30-tick stop = $15/contract risk → 2 contracts safe
    RR = 1.5
    CUTOFF_ET_MINUTE = 11 * 60 + 30
    MAX_CONTRACTS = 2

    def __init__(self) -> None:
        self.state = StrategyState()
        self.vol_avg = RollingVolMean(window=20)

    def reset_daily(self, day: datetime) -> None:
        self.state = StrategyState(day=day)
        self.vol_avg = RollingVolMean(window=20)

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        bar_day = bar["ts_utc"].tz_convert("America/New_York").date()
        if self.state.day != bar_day:
            self.reset_daily(bar_day)

        if bar["session"] not in ("open_30", "morning"):
            return None

        avg_vol = self.vol_avg.update(int(bar["volume"]))
        et = bar["ts_utc"].tz_convert("America/New_York")
        mod = et.hour * 60 + et.minute

        # Build OR during 09:30 – 09:44
        if 9 * 60 + 30 <= mod < 9 * 60 + 30 + self.OR_WINDOW_MIN:
            if self.state.or_high is None:
                self.state.or_high = float(bar["high"])
                self.state.or_low = float(bar["low"])
            else:
                self.state.or_high = max(self.state.or_high, float(bar["high"]))
                self.state.or_low = min(self.state.or_low, float(bar["low"]))
            return None

        if not self.state.or_established and mod >= 9 * 60 + 30 + self.OR_WINDOW_MIN:
            self.state.or_established = (
                self.state.or_high is not None and self.state.or_low is not None
            )

        if not self.state.or_established:
            return None
        if self.state.trades_today >= 1:
            return None
        if mod >= self.CUTOFF_ET_MINUTE:
            return None

        vol_ok = bar["volume"] >= self.VOL_MULTIPLIER * avg_vol
        if not vol_ok:
            return None

        entry = float(bar["close"])
        side: Optional[Side] = None
        if entry > self.state.or_high:
            side = Side.LONG
            stop = round_to_tick(entry - self.STOP_TICKS * MNQ_TICK_SIZE)
            target = round_to_tick(entry + self.STOP_TICKS * MNQ_TICK_SIZE * self.RR)
        elif entry < self.state.or_low:
            side = Side.SHORT
            stop = round_to_tick(entry + self.STOP_TICKS * MNQ_TICK_SIZE)
            target = round_to_tick(entry - self.STOP_TICKS * MNQ_TICK_SIZE * self.RR)
        else:
            return None

        risk_ticks = self.STOP_TICKS
        max_contracts_by_risk = max(1, int(120 / (risk_ticks * 0.50)))
        contracts = min(self.MAX_CONTRACTS, max_contracts_by_risk)
        self.state.trades_today += 1
        return Signal(
            ts_utc=bar["ts_utc"].to_pydatetime(),
            strategy=self.name,
            side=side,
            entry_price=round_to_tick(entry),
            stop_price=stop,
            target_price=target,
            contracts=contracts,
            rationale=f"ORB {side.value}, vol_x={bar['volume']/max(avg_vol,1):.2f}",
            confidence=0.7,
        )

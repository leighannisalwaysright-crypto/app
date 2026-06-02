"""
Opening Range Breakout (ORB) — v3 with Pattern #3 (delay) + Pattern #4 (pullback conf) + #5.
"""
from __future__ import annotations
from datetime import datetime
from typing import Optional
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE
from .base import Signal, Side, StrategyState, round_to_tick
from .indicators import RollingVolMean
from .trend_context import is_counter_trend


class ORBStrategy:
    name = "orb_15m"
    OR_WINDOW_MIN = 15
    VOL_MULTIPLIER = 1.2
    STOP_TICKS = 30
    RR = 1.5
    START_AFTER_MOD = 9 * 60 + 50            # Pattern #3
    CUTOFF_ET_MINUTE = 11 * 60 + 30
    MAX_CONTRACTS = 2
    PULLBACK_TICKS = 5                        # Pattern #4

    def __init__(self) -> None:
        self.state = StrategyState()
        self.vol_avg = RollingVolMean(window=20)
        self._broke_above: bool = False
        self._broke_below: bool = False
        self._pullback_above: bool = False
        self._pullback_below: bool = False

    def reset_daily(self, day: datetime) -> None:
        self.state = StrategyState(day=day)
        self.vol_avg = RollingVolMean(window=20)
        self._broke_above = self._broke_below = False
        self._pullback_above = self._pullback_below = False

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        bar_day = bar["ts_utc"].tz_convert("America/New_York").date()
        if self.state.day != bar_day:
            self.reset_daily(bar_day)
        if bar["session"] not in ("open_30", "morning"):
            return None
        avg_vol = self.vol_avg.update(int(bar["volume"]))
        et = bar["ts_utc"].tz_convert("America/New_York")
        mod = et.hour * 60 + et.minute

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
        if not self.state.or_established or self.state.trades_today >= 1:
            return None
        if mod < self.START_AFTER_MOD or mod >= self.CUTOFF_ET_MINUTE:
            return None

        or_h, or_l = self.state.or_high, self.state.or_low

        # Pattern #4: break → pullback → resume
        if not self._broke_above and bar["high"] > or_h:
            self._broke_above = True
            return None
        if not self._broke_below and bar["low"] < or_l:
            self._broke_below = True
            return None

        if self._broke_above and not self._pullback_above:
            if bar["low"] <= or_h - self.PULLBACK_TICKS * MNQ_TICK_SIZE:
                self._pullback_above = True
            return None
        if self._broke_below and not self._pullback_below:
            if bar["high"] >= or_l + self.PULLBACK_TICKS * MNQ_TICK_SIZE:
                self._pullback_below = True
            return None

        vol_ok = bar["volume"] >= self.VOL_MULTIPLIER * avg_vol
        entry = float(bar["close"])
        side: Optional[Side] = None
        if self._pullback_above and entry > or_h and vol_ok:
            side = Side.LONG
            stop = round_to_tick(entry - self.STOP_TICKS * MNQ_TICK_SIZE)
            target = round_to_tick(entry + self.STOP_TICKS * MNQ_TICK_SIZE * self.RR)
        elif self._pullback_below and entry < or_l and vol_ok:
            side = Side.SHORT
            stop = round_to_tick(entry + self.STOP_TICKS * MNQ_TICK_SIZE)
            target = round_to_tick(entry - self.STOP_TICKS * MNQ_TICK_SIZE * self.RR)
        else:
            return None

        # Pattern #5: counter-trend filter
        probe = Signal(ts_utc=bar["ts_utc"].to_pydatetime(), strategy=self.name, side=side,
                       entry_price=entry, stop_price=stop, target_price=target, contracts=1)
        ct, _ = is_counter_trend(probe, history, mod)
        if ct:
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
            rationale=f"ORB {side.value} break+pullback+resume",
            confidence=0.7,
        )

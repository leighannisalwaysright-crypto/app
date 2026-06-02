"""
Initial Balance Break v3 — Pattern #4 (pullback confirmation) + Pattern #5 (counter-trend filter).
"""
from __future__ import annotations
from datetime import datetime
from typing import Optional
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE
from .base import Signal, Side, StrategyState, round_to_tick
from .trend_context import is_counter_trend


class IBBreakStrategy:
    name = "ib_break"
    START_ET_MINUTE = 10 * 60 + 30
    CUTOFF_ET_MINUTE = 14 * 60
    STOP_TICKS = 40
    RR = 1.5
    MAX_CONTRACTS = 2
    PULLBACK_TICKS = 6

    def __init__(self) -> None:
        self.state = StrategyState()
        self._broke_above: bool = False
        self._broke_below: bool = False
        self._pullback_above: bool = False
        self._pullback_below: bool = False

    def reset_daily(self, day: datetime) -> None:
        self.state = StrategyState(day=day)
        self._broke_above = self._broke_below = False
        self._pullback_above = self._pullback_below = False

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        bar_day = bar["ts_utc"].tz_convert("America/New_York").date()
        if self.state.day != bar_day:
            self.reset_daily(bar_day)
        if bar["session"] not in ("open_30", "morning", "midday", "power_hour"):
            return None
        et = bar["ts_utc"].tz_convert("America/New_York")
        mod = et.hour * 60 + et.minute

        # Build IB 09:30–10:29
        if 9 * 60 + 30 <= mod < self.START_ET_MINUTE:
            if self.state.ib_high is None:
                self.state.ib_high = float(bar["high"])
                self.state.ib_low = float(bar["low"])
            else:
                self.state.ib_high = max(self.state.ib_high, float(bar["high"]))
                self.state.ib_low = min(self.state.ib_low, float(bar["low"]))
            return None

        if not self.state.ib_established and mod >= self.START_ET_MINUTE:
            self.state.ib_established = (
                self.state.ib_high is not None and self.state.ib_low is not None
            )
        if not self.state.ib_established or self.state.trades_today >= 1:
            return None
        if mod >= self.CUTOFF_ET_MINUTE:
            return None

        ib_h, ib_l = self.state.ib_high, self.state.ib_low

        # Phase 1: detect break (Pattern #4)
        if not self._broke_above and bar["high"] > ib_h:
            self._broke_above = True
            return None
        if not self._broke_below and bar["low"] < ib_l:
            self._broke_below = True
            return None

        # Phase 2: require pullback BACK into IB
        if self._broke_above and not self._pullback_above:
            if bar["low"] <= ib_h - self.PULLBACK_TICKS * MNQ_TICK_SIZE:
                self._pullback_above = True
            return None
        if self._broke_below and not self._pullback_below:
            if bar["high"] >= ib_l + self.PULLBACK_TICKS * MNQ_TICK_SIZE:
                self._pullback_below = True
            return None

        # Phase 3: resumption
        entry = float(bar["close"])
        side: Optional[Side] = None
        if self._pullback_above and entry > ib_h:
            side = Side.LONG
        elif self._pullback_below and entry < ib_l:
            side = Side.SHORT
        else:
            return None

        stop_dist = self.STOP_TICKS * MNQ_TICK_SIZE
        if side == Side.LONG:
            stop = round_to_tick(entry - stop_dist)
            target = round_to_tick(entry + stop_dist * self.RR)
        else:
            stop = round_to_tick(entry + stop_dist)
            target = round_to_tick(entry - stop_dist * self.RR)

        # Pattern #5: counter-trend filter
        ct, _ = is_counter_trend(
            Signal(ts_utc=bar["ts_utc"].to_pydatetime(), strategy=self.name, side=side,
                   entry_price=entry, stop_price=stop, target_price=target, contracts=1),
            history, mod,
        )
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
            rationale=f"IB break+pullback+resume {side.value}",
            confidence=0.65,
        )

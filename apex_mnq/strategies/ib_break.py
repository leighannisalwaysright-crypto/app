"""
Initial Balance Break strategy.

RULES:
  1. Mark Initial Balance = high/low of first hour of RTH (09:30–10:30 ET).
  2. After 10:30 ET, wait for a CLOSE outside the IB.
  3. Then wait for a retest: a bar whose low touches IB high (for long) or
     whose high touches IB low (for short) WITHOUT closing back inside.
  4. Trigger on the next bar that closes again in the breakout direction.
  5. Stop = IB midpoint (so we exit if the retest fails).
  6. Target = IB range × 1.0 from breakout level (measured-move).
  7. Window: 10:30 – 14:00 ET. Skip if IB range < 15 ticks or > 80 ticks.
"""
from __future__ import annotations
from datetime import datetime
from typing import Optional
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE
from .base import Signal, Side, StrategyState, round_to_tick


class IBBreakStrategy:
    name = "ib_break"
    IB_DURATION_MIN = 60
    START_ET_MINUTE = 10 * 60 + 30
    CUTOFF_ET_MINUTE = 14 * 60
    MIN_IB_TICKS = 15
    MAX_IB_TICKS = 80
    MAX_CONTRACTS = 2

    def __init__(self) -> None:
        self.state = StrategyState()
        self._broke_above: bool = False
        self._broke_below: bool = False
        self._retested_above: bool = False
        self._retested_below: bool = False

    def reset_daily(self, day: datetime) -> None:
        self.state = StrategyState(day=day)
        self._broke_above = self._broke_below = False
        self._retested_above = self._retested_below = False

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        bar_day = bar["ts_utc"].tz_convert("America/New_York").date()
        if self.state.day != bar_day:
            self.reset_daily(bar_day)

        if bar["session"] not in ("open_30", "morning", "midday", "power_hour"):
            return None

        et = bar["ts_utc"].tz_convert("America/New_York")
        mod = et.hour * 60 + et.minute

        # Build IB during 09:30 – 10:29
        if 9 * 60 + 30 <= mod < self.START_ET_MINUTE:
            if self.state.ib_high is None:
                self.state.ib_high = float(bar["high"])
                self.state.ib_low = float(bar["low"])
            else:
                self.state.ib_high = max(self.state.ib_high, float(bar["high"]))
                self.state.ib_low = min(self.state.ib_low, float(bar["low"]))
            return None

        if not self.state.ib_established and mod >= self.START_ET_MINUTE:
            if self.state.ib_high is None or self.state.ib_low is None:
                return None
            ib_ticks = int(round((self.state.ib_high - self.state.ib_low) / MNQ_TICK_SIZE))
            self.state.ib_established = self.MIN_IB_TICKS <= ib_ticks <= self.MAX_IB_TICKS
            self.state.extras["ib_ticks"] = ib_ticks

        if not self.state.ib_established or self.state.trades_today >= 1:
            return None
        if mod >= self.CUTOFF_ET_MINUTE:
            return None

        ib_h, ib_l = self.state.ib_high, self.state.ib_low
        ib_mid = (ib_h + ib_l) / 2.0
        ib_range = ib_h - ib_l

        # Phase 1: detect break
        if not self._broke_above and bar["close"] > ib_h:
            self._broke_above = True
        if not self._broke_below and bar["close"] < ib_l:
            self._broke_below = True

        # Phase 2: detect retest (low touches IB high & doesn't close below)
        if self._broke_above and not self._retested_above:
            if bar["low"] <= ib_h and bar["close"] > ib_h:
                self._retested_above = True
                return None

        if self._broke_below and not self._retested_below:
            if bar["high"] >= ib_l and bar["close"] < ib_l:
                self._retested_below = True
                return None

        # Phase 3: trigger on next break-direction close after retest
        if self._retested_above and bar["close"] > ib_h:
            return self._build(bar, Side.LONG, ib_h, ib_mid, ib_range)
        if self._retested_below and bar["close"] < ib_l:
            return self._build(bar, Side.SHORT, ib_l, ib_mid, ib_range)

        return None

    def _build(self, bar: pd.Series, side: Side, level: float, ib_mid: float, ib_range: float) -> Optional[Signal]:
        entry = float(bar["close"])
        if side == Side.LONG:
            stop = round_to_tick(ib_mid)
            target = round_to_tick(level + ib_range)
        else:
            stop = round_to_tick(ib_mid)
            target = round_to_tick(level - ib_range)
        risk_ticks = int(round(abs(entry - stop) / MNQ_TICK_SIZE))
        if risk_ticks <= 0:
            return None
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
            rationale=f"IB break {side.value} retest, ib={int(ib_range/MNQ_TICK_SIZE)}t",
            confidence=0.65,
        )

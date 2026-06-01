"""
VWAP Continuation strategy — trend-day pullback to VWAP.

RULES:
  1. Establish bias by 10:30 ET:
       - bullish: at least 75% of 1-min closes since open are ABOVE session VWAP
       - bearish: at least 75% BELOW
  2. After 10:30 ET, wait for pullback INTO VWAP (low touches or crosses VWAP).
  3. Entry on the next 1-min bar that closes back on the bias side with the
     close > prior bar's high (long) or < prior bar's low (short).
  4. Stop: 1.0× current ATR(14) away from entry.
  5. Target: 1.5× risk (1.5R).
  6. Max 1 trade per day per side; cut off at 14:30 ET.
"""
from __future__ import annotations
from datetime import datetime
from typing import Optional
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE
from .base import Signal, Side, StrategyState, round_to_tick
from .indicators import SessionVWAP, ATR, typical_price


class VWAPContinuationStrategy:
    name = "vwap_continuation"
    BIAS_THRESHOLD = 0.75
    BIAS_CHECK_ET_MINUTE = 10 * 60 + 30
    CUTOFF_ET_MINUTE = 14 * 60 + 30
    RR = 1.5
    MAX_CONTRACTS = 2
    MIN_STOP_TICKS = 8
    MAX_STOP_TICKS = 60

    def __init__(self) -> None:
        self.state = StrategyState()
        self.vwap = SessionVWAP()
        self.atr = ATR(period=14)
        self._above: int = 0
        self._below: int = 0
        self._rth_bars: int = 0
        self._pullback_armed: bool = False
        self._bias: Optional[Side] = None
        self._prev_bar: Optional[pd.Series] = None

    def reset_daily(self, day: datetime) -> None:
        self.state = StrategyState(day=day)
        self.vwap.reset()
        self.atr = ATR(period=14)
        self._above = self._below = self._rth_bars = 0
        self._pullback_armed = False
        self._bias = None
        self._prev_bar = None

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        bar_day = bar["ts_utc"].tz_convert("America/New_York").date()
        if self.state.day != bar_day:
            self.reset_daily(bar_day)

        # Only RTH
        if bar["session"] not in ("open_30", "morning", "midday", "power_hour"):
            self._prev_bar = bar
            return None

        # Update VWAP + ATR streaming
        tp = typical_price(bar)
        self.vwap.update(tp, int(bar["volume"]))
        self.atr.update(float(bar["high"]), float(bar["low"]), float(bar["close"]))
        self._rth_bars += 1
        v = self.vwap.value
        if v is not None:
            if bar["close"] > v:
                self._above += 1
            elif bar["close"] < v:
                self._below += 1

        et = bar["ts_utc"].tz_convert("America/New_York")
        mod = et.hour * 60 + et.minute

        # Bias determination at 10:30
        if self._bias is None and mod >= self.BIAS_CHECK_ET_MINUTE and self._rth_bars >= 30:
            above_pct = self._above / self._rth_bars
            below_pct = self._below / self._rth_bars
            if above_pct >= self.BIAS_THRESHOLD:
                self._bias = Side.LONG
            elif below_pct >= self.BIAS_THRESHOLD:
                self._bias = Side.SHORT

        signal: Optional[Signal] = None
        if (self._bias is not None
                and not self.state.trades_today
                and mod < self.CUTOFF_ET_MINUTE
                and v is not None
                and self.atr.value is not None
                and self._prev_bar is not None):

            # Detect pullback into VWAP
            if self._bias == Side.LONG and bar["low"] <= v:
                self._pullback_armed = True
            if self._bias == Side.SHORT and bar["high"] >= v:
                self._pullback_armed = True

            # Trigger
            if self._pullback_armed:
                if self._bias == Side.LONG and bar["close"] > self._prev_bar["high"] and bar["close"] > v:
                    signal = self._build(bar, Side.LONG)
                elif self._bias == Side.SHORT and bar["close"] < self._prev_bar["low"] and bar["close"] < v:
                    signal = self._build(bar, Side.SHORT)

        self._prev_bar = bar
        return signal

    def _build(self, bar: pd.Series, side: Side) -> Optional[Signal]:
        entry = float(bar["close"])
        atr_val = self.atr.value
        stop_dist = max(atr_val, 4 * MNQ_TICK_SIZE)  # never less than 4 ticks
        if side == Side.LONG:
            stop = round_to_tick(entry - stop_dist)
            target = round_to_tick(entry + stop_dist * self.RR)
        else:
            stop = round_to_tick(entry + stop_dist)
            target = round_to_tick(entry - stop_dist * self.RR)
        risk_ticks = int(round(abs(entry - stop) / MNQ_TICK_SIZE))
        if not (self.MIN_STOP_TICKS <= risk_ticks <= self.MAX_STOP_TICKS):
            return None
        max_contracts_by_risk = max(1, int(120 / (risk_ticks * 0.50)))
        contracts = min(self.MAX_CONTRACTS, max_contracts_by_risk)
        self.state.trades_today += 1
        self._pullback_armed = False  # consume trigger
        return Signal(
            ts_utc=bar["ts_utc"].to_pydatetime(),
            strategy=self.name,
            side=side,
            entry_price=round_to_tick(entry),
            stop_price=stop,
            target_price=target,
            contracts=contracts,
            rationale=f"VWAP cont {side.value}, atr={atr_val:.2f}, bias={self._above}/{self._below}",
            confidence=0.65,
        )

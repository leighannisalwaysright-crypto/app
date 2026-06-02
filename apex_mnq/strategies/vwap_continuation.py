"""
VWAP Continuation v2 — aggressive amplification of our winning strategy.

Changes from v1:
  * Lower bias threshold 75% → 65% (more signals)
  * Allow re-entry up to 2× per day per side (capture sustained trends)
  * Use ATR-based stop, RR = 1.8 (vs 1.5)
  * Add trend-strength filter: require 1m close > 5-bar EMA for longs (resp. shorts)
  * Skip first 10 min after VWAP touches to avoid chop
"""
from __future__ import annotations
from datetime import datetime, timedelta
from typing import Optional, List
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE
from .base import Signal, Side, StrategyState, round_to_tick
from .indicators import SessionVWAP, ATR, typical_price
from .trend_context import is_counter_trend


class VWAPContinuationStrategy:
    name = "vwap_continuation"
    BIAS_THRESHOLD = 0.65
    BIAS_CHECK_ET_MINUTE = 10 * 60 + 15
    CUTOFF_ET_MINUTE = 14 * 60 + 30
    RR = 1.8
    MAX_CONTRACTS = 2
    MIN_STOP_TICKS = 8
    MAX_STOP_TICKS = 80
    MAX_TRADES_PER_DAY = 2
    REENTRY_COOLDOWN_MIN = 15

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
        self._ema5: Optional[float] = None
        self._last_entry_ts: Optional[datetime] = None

    def reset_daily(self, day: datetime) -> None:
        self.state = StrategyState(day=day)
        self.vwap.reset()
        self.atr = ATR(period=14)
        self._above = self._below = self._rth_bars = 0
        self._pullback_armed = False
        self._bias = None
        self._prev_bar = None
        self._ema5 = None
        self._last_entry_ts = None

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        bar_day = bar["ts_utc"].tz_convert("America/New_York").date()
        if self.state.day != bar_day:
            self.reset_daily(bar_day)

        if bar["session"] not in ("open_30", "morning", "midday", "power_hour"):
            self._prev_bar = bar
            return None

        tp = typical_price(bar)
        self.vwap.update(tp, int(bar["volume"]))
        self.atr.update(float(bar["high"]), float(bar["low"]), float(bar["close"]))
        # 5-bar EMA on close
        alpha = 2.0 / (5 + 1)
        c = float(bar["close"])
        self._ema5 = c if self._ema5 is None else alpha * c + (1 - alpha) * self._ema5
        self._rth_bars += 1
        v = self.vwap.value
        if v is not None:
            if bar["close"] > v:
                self._above += 1
            elif bar["close"] < v:
                self._below += 1

        et = bar["ts_utc"].tz_convert("America/New_York")
        mod = et.hour * 60 + et.minute

        # Bias check at 10:15 (earlier than v1 to allow more signals)
        if self._bias is None and mod >= self.BIAS_CHECK_ET_MINUTE and self._rth_bars >= 30:
            above_pct = self._above / self._rth_bars
            below_pct = self._below / self._rth_bars
            if above_pct >= self.BIAS_THRESHOLD:
                self._bias = Side.LONG
            elif below_pct >= self.BIAS_THRESHOLD:
                self._bias = Side.SHORT

        signal: Optional[Signal] = None
        if (self._bias is not None
                and self.state.trades_today < self.MAX_TRADES_PER_DAY
                and mod < self.CUTOFF_ET_MINUTE
                and v is not None
                and self.atr.value is not None
                and self._prev_bar is not None
                and self._ema5 is not None):

            # Re-entry cooldown
            in_cooldown = (self._last_entry_ts is not None and
                           (bar["ts_utc"].to_pydatetime() - self._last_entry_ts).total_seconds() < self.REENTRY_COOLDOWN_MIN * 60)

            if self._bias == Side.LONG and bar["low"] <= v:
                self._pullback_armed = True
            if self._bias == Side.SHORT and bar["high"] >= v:
                self._pullback_armed = True

            if self._pullback_armed and not in_cooldown:
                trend_ok_long = bar["close"] > self._ema5
                trend_ok_short = bar["close"] < self._ema5
                if (self._bias == Side.LONG and bar["close"] > self._prev_bar["high"]
                        and bar["close"] > v and trend_ok_long):
                    signal = self._build(bar, Side.LONG)
                elif (self._bias == Side.SHORT and bar["close"] < self._prev_bar["low"]
                        and bar["close"] < v and trend_ok_short):
                    signal = self._build(bar, Side.SHORT)

        self._prev_bar = bar
        return signal

    def _build(self, bar: pd.Series, side: Side) -> Optional[Signal]:
        entry = float(bar["close"])
        atr_val = self.atr.value
        stop_dist = max(atr_val * 1.0, 6 * MNQ_TICK_SIZE)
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
        self._pullback_armed = False
        self._last_entry_ts = bar["ts_utc"].to_pydatetime()
        return Signal(
            ts_utc=bar["ts_utc"].to_pydatetime(),
            strategy=self.name,
            side=side,
            entry_price=round_to_tick(entry),
            stop_price=stop,
            target_price=target,
            contracts=contracts,
            rationale=f"VWAP cont {side.value} #{self.state.trades_today}, atr={atr_val:.2f}",
            confidence=0.7,
        )

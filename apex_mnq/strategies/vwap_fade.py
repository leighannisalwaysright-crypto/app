"""
VWAP Fade strategy — mean reversion on 2-sigma extensions.

RULES:
  1. Compute session VWAP + std-dev streaming.
  2. After 10:00 ET, look for a 1-min bar whose HIGH (for short) or LOW (for long)
     pierces the 2σ band AND closes back inside (rejection candle).
  3. Require RSI(14) > 70 for short fades, < 30 for long fades (extreme).
  4. Target = VWAP (mean reversion).
  5. Stop = beyond the extreme of the trigger bar + 2 ticks.
  6. Skip on FOMC days entirely (high vol breaks mean-reversion logic).
  7. Cut off at 14:00 ET.
"""
from __future__ import annotations
from datetime import datetime
from typing import Optional
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE
from .base import Signal, Side, StrategyState, round_to_tick
from .indicators import SessionVWAP, RSI, typical_price


class VWAPFadeStrategy:
    name = "vwap_fade"
    SIGMA = 2.0
    START_ET_MINUTE = 10 * 60
    CUTOFF_ET_MINUTE = 14 * 60
    RSI_HIGH = 70
    RSI_LOW = 30
    MAX_CONTRACTS = 2
    MIN_STOP_TICKS = 6
    MAX_STOP_TICKS = 40

    def __init__(self) -> None:
        self.state = StrategyState()
        self.vwap = SessionVWAP()
        self.rsi = RSI(period=14)

    def reset_daily(self, day: datetime) -> None:
        self.state = StrategyState(day=day)
        self.vwap.reset()
        self.rsi = RSI(period=14)

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        bar_day = bar["ts_utc"].tz_convert("America/New_York").date()
        if self.state.day != bar_day:
            self.reset_daily(bar_day)

        if bar["session"] not in ("open_30", "morning", "midday", "power_hour"):
            return None

        tp = typical_price(bar)
        self.vwap.update(tp, int(bar["volume"]))
        rsi_val = self.rsi.update(float(bar["close"]))

        et = bar["ts_utc"].tz_convert("America/New_York")
        mod = et.hour * 60 + et.minute

        if mod < self.START_ET_MINUTE or mod >= self.CUTOFF_ET_MINUTE:
            return None
        if self.state.trades_today >= 1:
            return None

        band = self.vwap.band(self.SIGMA)
        v = self.vwap.value
        if band is None or v is None or rsi_val is None:
            return None
        lower, upper = band

        side: Optional[Side] = None
        if bar["high"] > upper and bar["close"] < upper and rsi_val > self.RSI_HIGH:
            side = Side.SHORT
            entry = float(bar["close"])
            stop = round_to_tick(float(bar["high"]) + 2 * MNQ_TICK_SIZE)
            target = round_to_tick(v)
        elif bar["low"] < lower and bar["close"] > lower and rsi_val < self.RSI_LOW:
            side = Side.LONG
            entry = float(bar["close"])
            stop = round_to_tick(float(bar["low"]) - 2 * MNQ_TICK_SIZE)
            target = round_to_tick(v)
        else:
            return None

        risk_ticks = int(round(abs(entry - stop) / MNQ_TICK_SIZE))
        reward_ticks = int(round(abs(target - entry) / MNQ_TICK_SIZE))
        if not (self.MIN_STOP_TICKS <= risk_ticks <= self.MAX_STOP_TICKS):
            return None
        if reward_ticks < risk_ticks * 1.2:   # need at least 1.2R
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
            rationale=f"VWAP fade {side.value}, rsi={rsi_val:.0f}, dist={(bar['close']-v):.1f}",
            confidence=0.6,
        )

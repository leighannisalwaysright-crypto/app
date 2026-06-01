"""Streaming + vectorized indicators used across strategies.

All indicators are 1-min bar based. Streaming versions update O(1) per bar
so they're cheap to run inside the live engine.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from collections import deque
from typing import Deque, Optional
import math
import pandas as pd
import numpy as np


# ─────────────────────────── Streaming session VWAP ──────────────────────────
@dataclass
class SessionVWAP:
    """Session-anchored VWAP with running std-dev bands.

    Reset at start of each RTH session via reset().
    """
    pv_sum: float = 0.0
    v_sum: float = 0.0
    pv2_sum: float = 0.0      # for variance

    def reset(self) -> None:
        self.pv_sum = self.v_sum = self.pv2_sum = 0.0

    def update(self, typical_price: float, volume: int) -> None:
        self.pv_sum += typical_price * volume
        self.v_sum += volume
        self.pv2_sum += (typical_price ** 2) * volume

    @property
    def value(self) -> Optional[float]:
        if self.v_sum == 0:
            return None
        return self.pv_sum / self.v_sum

    @property
    def std(self) -> Optional[float]:
        if self.v_sum == 0 or self.value is None:
            return None
        var = (self.pv2_sum / self.v_sum) - (self.value ** 2)
        return math.sqrt(max(var, 0.0))

    def band(self, n_sigma: float) -> Optional[tuple[float, float]]:
        v = self.value
        s = self.std
        if v is None or s is None:
            return None
        return v - n_sigma * s, v + n_sigma * s


# ─────────────────────────── Streaming ATR (Wilder) ──────────────────────────
@dataclass
class ATR:
    period: int = 14
    prev_close: Optional[float] = None
    _atr: Optional[float] = None
    _seed: list = field(default_factory=list)

    def update(self, high: float, low: float, close: float) -> Optional[float]:
        if self.prev_close is None:
            tr = high - low
        else:
            tr = max(high - low, abs(high - self.prev_close), abs(low - self.prev_close))
        self.prev_close = close

        if self._atr is None:
            self._seed.append(tr)
            if len(self._seed) >= self.period:
                self._atr = sum(self._seed) / self.period
            return self._atr
        self._atr = (self._atr * (self.period - 1) + tr) / self.period
        return self._atr

    @property
    def value(self) -> Optional[float]:
        return self._atr


# ─────────────────────────── Streaming RSI ──────────────────────────
@dataclass
class RSI:
    period: int = 14
    prev_close: Optional[float] = None
    avg_gain: float = 0.0
    avg_loss: float = 0.0
    _seeded: bool = False
    _seed_gains: list = field(default_factory=list)
    _seed_losses: list = field(default_factory=list)

    def update(self, close: float) -> Optional[float]:
        if self.prev_close is None:
            self.prev_close = close
            return None
        change = close - self.prev_close
        gain = max(change, 0)
        loss = max(-change, 0)
        self.prev_close = close

        if not self._seeded:
            self._seed_gains.append(gain)
            self._seed_losses.append(loss)
            if len(self._seed_gains) >= self.period:
                self.avg_gain = sum(self._seed_gains) / self.period
                self.avg_loss = sum(self._seed_losses) / self.period
                self._seeded = True
            else:
                return None
        else:
            self.avg_gain = (self.avg_gain * (self.period - 1) + gain) / self.period
            self.avg_loss = (self.avg_loss * (self.period - 1) + loss) / self.period

        if self.avg_loss == 0:
            return 100.0
        rs = self.avg_gain / self.avg_loss
        return 100 - (100 / (1 + rs))


# ─────────────────────────── Rolling volume average ──────────────────────────
@dataclass
class RollingVolMean:
    window: int = 20
    _buf: Deque[int] = field(default_factory=deque)
    _sum: int = 0

    def update(self, volume: int) -> float:
        self._buf.append(volume)
        self._sum += volume
        if len(self._buf) > self.window:
            self._sum -= self._buf.popleft()
        return self._sum / len(self._buf)


# ─────────────────────────── Helpers ──────────────────────────
def typical_price(bar: pd.Series) -> float:
    return (bar["high"] + bar["low"] + bar["close"]) / 3.0


def is_first_bar_of_session(bar: pd.Series, prev_session: Optional[str]) -> bool:
    """True when current bar is in 'open_30' and previous bar wasn't."""
    return bar["session"] == "open_30" and prev_session != "open_30"

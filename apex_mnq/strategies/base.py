"""Strategy base classes and Signal/Trade primitives."""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional, Protocol
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE, MNQ_TICK_VALUE


class Side(str, Enum):
    LONG = "long"
    SHORT = "short"


@dataclass(frozen=True)
class Signal:
    """A proposed trade. Stops/targets are PRICES, not ticks."""
    ts_utc: datetime
    strategy: str
    side: Side
    entry_price: float
    stop_price: float
    target_price: float
    contracts: int = 1
    rationale: str = ""
    confidence: float = 0.7

    @property
    def risk_ticks(self) -> int:
        return int(round(abs(self.entry_price - self.stop_price) / MNQ_TICK_SIZE))

    @property
    def reward_ticks(self) -> int:
        return int(round(abs(self.target_price - self.entry_price) / MNQ_TICK_SIZE))

    @property
    def risk_dollars(self) -> float:
        return self.risk_ticks * MNQ_TICK_VALUE * self.contracts

    @property
    def reward_dollars(self) -> float:
        return self.reward_ticks * MNQ_TICK_VALUE * self.contracts

    @property
    def rr(self) -> float:
        return self.reward_ticks / max(self.risk_ticks, 1)


class Strategy(Protocol):
    """All strategies implement this interface."""
    name: str

    def reset_daily(self, day: datetime) -> None: ...

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        """Called once per closed 1-min bar (RTH only).

        Args:
            bar: the just-closed bar (row from the DataFrame).
            history: all bars so far today, including this one, indexed 0..N-1.
        Returns:
            A Signal if an entry triggers, else None.
        """
        ...


@dataclass
class StrategyState:
    """Common per-day state most strategies need."""
    day: Optional[datetime] = None
    or_high: Optional[float] = None
    or_low: Optional[float] = None
    or_established: bool = False
    ib_high: Optional[float] = None
    ib_low: Optional[float] = None
    ib_established: bool = False
    trades_today: int = 0
    in_position: bool = False
    last_signal_ts: Optional[datetime] = None
    cooldown_until: Optional[datetime] = None
    # rolling state
    vwap_num: float = 0.0       # sum(price * vol)
    vwap_den: float = 0.0       # sum(vol)
    vwap_sq_num: float = 0.0    # sum((price - vwap)^2 * vol) approx via Welford
    bars_today: int = 0
    extras: dict = field(default_factory=dict)


def round_to_tick(price: float) -> float:
    return round(price / MNQ_TICK_SIZE) * MNQ_TICK_SIZE

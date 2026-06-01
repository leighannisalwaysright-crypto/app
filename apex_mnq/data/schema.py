"""Canonical schemas for the Apex MNQ data layer."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime

# Canonical column order for all bar DataFrames stored on disk.
BAR_COLUMNS = [
    "ts_utc",      # pandas Timestamp, tz=UTC (bar OPEN time)
    "open",        # float
    "high",        # float
    "low",         # float
    "close",       # float
    "volume",      # int
    "symbol",      # str, e.g. "MNQ"
    "session",     # str, one of SESSION_TAGS
    "news_block",  # bool, True if within +/- 2 min of red-folder event
]

SESSION_TAGS = (
    "overnight",     # 00:00–03:59 ET
    "premkt",        # 04:00–09:29 ET
    "open_30",       # 09:30–09:59 ET  (highest edge window)
    "morning",       # 10:00–11:59 ET
    "midday",        # 12:00–13:59 ET  (lowest edge — chop)
    "power_hour",    # 14:00–14:59 ET
    "close",         # 15:00–15:59 ET
    "after_hours",   # 16:00–17:59 ET
    "closed",        # CME daily break / weekend
)


@dataclass(frozen=True)
class Bar:
    """A single OHLCV bar in canonical form."""
    ts_utc: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int
    symbol: str = "MNQ"

    @property
    def midpoint(self) -> float:
        return (self.high + self.low) / 2.0


# MNQ contract specs (CME)
MNQ_TICK_SIZE = 0.25          # index points
MNQ_TICK_VALUE = 0.50         # USD per tick per contract
MNQ_POINT_VALUE = 2.00        # USD per index point per contract
MNQ_RTH_OPEN_ET = "09:30"
MNQ_RTH_CLOSE_ET = "16:00"
MNQ_FORCE_FLAT_ET = "15:55"   # Per compliance contract R-S2

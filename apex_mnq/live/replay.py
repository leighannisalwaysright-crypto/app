"""
Replay mode — feeds historical MNQ bars into a LiveEngine at simulated speed.

Two modes:
  fast: 100x speed (1 minute of market = 0.6s real time)
  realtime: 1:1 speed (1 minute = 60s) — for true paper trading
"""
from __future__ import annotations
import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional
import pandas as pd

from apex_mnq.data import load_mnq
from .engine import LiveEngine

logger = logging.getLogger(__name__)


class ReplayDriver:
    """Drives a LiveEngine with historical bars at configurable speed."""

    def __init__(self, engine: LiveEngine, start: str, end: str,
                 speed: float = 100.0, rth_only: bool = True):
        self.engine = engine
        self.start = start
        self.end = end
        self.speed = speed
        self.rth_only = rth_only
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._bars: Optional[pd.DataFrame] = None
        self._cursor: int = 0
        self.status: str = "idle"

    def _load(self):
        df = load_mnq(self.start, self.end, rth_only=self.rth_only).reset_index(drop=True)
        return df

    async def run(self):
        self._bars = self._load()
        self.status = "running"
        self._running = True
        sleep_per_bar = 60.0 / self.speed   # 1 min bar at 100x speed = 0.6s
        history_buffer = []
        for i in range(len(self._bars)):
            if not self._running:
                break
            bar = self._bars.iloc[i]
            history_buffer.append(bar)
            history_df = pd.DataFrame(history_buffer)
            try:
                await self.engine.on_bar(bar, history_df)
            except Exception as e:
                logger.exception("engine.on_bar failed: %s", e)
            self._cursor = i + 1
            await asyncio.sleep(sleep_per_bar)
        self.status = "complete"
        self._running = False

    def start_background(self):
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self.run())

    def stop(self):
        self._running = False
        self.status = "stopped"

    def progress(self) -> dict:
        total = len(self._bars) if self._bars is not None else 0
        return {
            "status": self.status,
            "cursor": self._cursor,
            "total_bars": total,
            "pct": round(100 * self._cursor / max(total, 1), 1),
            "start": self.start,
            "end": self.end,
            "speed": self.speed,
            "current_ts": self._bars.iloc[self._cursor - 1]["ts_utc"].isoformat() if self._cursor and self._bars is not None else None,
        }

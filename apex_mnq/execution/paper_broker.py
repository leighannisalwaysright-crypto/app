"""
Paper Broker — simulated bracket-order broker with realistic fills.

Same interface that the future Tradovate/TradersPost client will expose, so
the live engine can swap implementations via config.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Callable, Dict
from uuid import uuid4

from apex_mnq.strategies import Signal, Side
from apex_mnq.data.schema import MNQ_TICK_SIZE, MNQ_POINT_VALUE


SLIPPAGE_TICKS_STOP = 1
COMMISSION_PER_CONTRACT_RT = 0.74


@dataclass
class Position:
    id: str
    signal: Signal
    entry_ts: datetime
    entry_fill: float
    qty: int
    side: Side
    stop: float
    target: float
    realized_pnl: float = 0.0
    closed: bool = False
    exit_ts: Optional[datetime] = None
    exit_fill: Optional[float] = None
    exit_reason: str = ""
    commission: float = 0.0

    def mark(self, mark_price: float) -> float:
        direction = 1 if self.side == Side.LONG else -1
        return direction * (mark_price - self.entry_fill) * MNQ_POINT_VALUE * self.qty


@dataclass
class PaperBroker:
    """In-memory bracket broker. on_bar() is the tick of life."""
    positions: List[Position] = field(default_factory=list)
    closed_trades: List[Position] = field(default_factory=list)
    on_trade_close: Optional[Callable[[Position], None]] = None
    on_position_open: Optional[Callable[[Position], None]] = None

    def place_bracket(self, signal: Signal, fill_price: float, ts: datetime) -> Position:
        """Open a bracket position at fill_price with attached stop+target."""
        pos = Position(
            id=str(uuid4())[:8],
            signal=signal,
            entry_ts=ts,
            entry_fill=fill_price,
            qty=signal.contracts,
            side=signal.side,
            stop=signal.stop_price,
            target=signal.target_price,
        )
        self.positions.append(pos)
        if self.on_position_open:
            self.on_position_open(pos)
        return pos

    def on_bar(self, bar) -> List[Position]:
        """Check open positions against this bar's range. Close any hit. Return closed list."""
        closed_now: List[Position] = []
        still_open: List[Position] = []
        for pos in self.positions:
            hit_stop = False
            hit_target = False
            if pos.side == Side.LONG:
                hit_stop = bar["low"] <= pos.stop
                hit_target = bar["high"] >= pos.target
            else:
                hit_stop = bar["high"] >= pos.stop
                hit_target = bar["low"] <= pos.target

            if hit_stop or hit_target:
                if hit_stop:
                    slip = SLIPPAGE_TICKS_STOP * MNQ_TICK_SIZE
                    fill = pos.stop - slip if pos.side == Side.LONG else pos.stop + slip
                    pos.exit_reason = "stop"
                else:
                    fill = pos.target
                    pos.exit_reason = "target"
                self._close(pos, fill, bar["ts_utc"].to_pydatetime() if hasattr(bar["ts_utc"], 'to_pydatetime') else bar["ts_utc"])
                closed_now.append(pos)
            else:
                still_open.append(pos)
        self.positions = still_open
        return closed_now

    def force_flat_all(self, mark_price: float, ts: datetime, reason: str = "force_flat") -> List[Position]:
        closed_now = []
        for pos in self.positions:
            pos.exit_reason = reason
            self._close(pos, mark_price, ts)
            closed_now.append(pos)
        self.positions = []
        return closed_now

    def _close(self, pos: Position, fill: float, ts: datetime) -> None:
        direction = 1 if pos.side == Side.LONG else -1
        gross = direction * (fill - pos.entry_fill) * MNQ_POINT_VALUE * pos.qty
        commission = COMMISSION_PER_CONTRACT_RT * pos.qty
        pos.realized_pnl = gross - commission
        pos.commission = commission
        pos.exit_fill = fill
        pos.exit_ts = ts
        pos.closed = True
        self.closed_trades.append(pos)
        if self.on_trade_close:
            self.on_trade_close(pos)

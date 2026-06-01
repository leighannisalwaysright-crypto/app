"""
Live trading engine — orchestrates strategy + LLM + risk + broker.

Two modes:
  REPLAY  — feeds historical bars at simulated real-time speed (default)
  LIVE    — feeds Databento real-time WebSocket (future, not yet implemented)

Signal lifecycle:
  bar arrives → composite strategy emits signal → LLM filter (confidence-scaled)
    → risk governor evaluates → if PASS, enqueue for human confirmation
    → on confirm (or auto-skip after 30s if confirm_required=True) → broker places bracket
    → broker monitors bars, closes on stop/target → updates governor
"""
from __future__ import annotations
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Callable
from uuid import uuid4
import pandas as pd

from apex_mnq.strategies import Signal, Side
from apex_mnq.llm import LLMTradeFilterV2, build_default_composite
from apex_mnq.risk import RiskGovernor, Verdict
from apex_mnq.execution import PaperBroker, Position
from apex_mnq.data.schema import MNQ_FORCE_FLAT_ET

logger = logging.getLogger(__name__)


@dataclass
class PendingSignal:
    id: str
    signal: Signal
    created_at: datetime
    expires_at: datetime
    confidence: float
    reasoning: str
    governor_decision: dict
    status: str = "pending"   # pending | confirmed | rejected | expired


@dataclass
class LiveEngine:
    """Single-instrument MNQ live trading engine."""
    governor: RiskGovernor = field(default_factory=RiskGovernor)
    broker: PaperBroker = field(default_factory=PaperBroker)
    filter: Optional[LLMTradeFilterV2] = None
    confirm_window_seconds: int = 30
    require_confirm: bool = True
    auto_confirm: bool = False   # for backtest/replay mode without human

    pending: List[PendingSignal] = field(default_factory=list)
    trade_log: List[dict] = field(default_factory=list)
    signal_log: List[dict] = field(default_factory=list)
    last_bar_ts: Optional[datetime] = None
    last_bar_close: float = 0.0
    last_day: Optional[object] = None
    history_buffer: List[pd.Series] = field(default_factory=list)

    def __post_init__(self):
        if self.filter is None:
            self.filter = LLMTradeFilterV2(build_default_composite(), min_confidence=0.7)
        # Wire broker callbacks to governor
        self.broker.on_trade_close = self._on_trade_closed
        self.broker.on_position_open = self._on_position_opened

    # ─────────────────────────── Public API ──────────────────────────────
    async def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> None:
        """Process one closed 1-min bar."""
        self.last_bar_ts = bar["ts_utc"].to_pydatetime() if hasattr(bar["ts_utc"], 'to_pydatetime') else bar["ts_utc"]
        self.last_bar_close = float(bar["close"])
        bar_day = bar["ts_utc"].tz_convert("America/New_York").date()

        if self.last_day != bar_day and self.last_day is not None:
            self.governor.on_session_close(self.last_day, self.last_bar_ts)
        self.last_day = bar_day

        # 0. Cleanup expired pending signals
        now = datetime.now(timezone.utc)
        for ps in self.pending:
            if ps.status == "pending" and now >= ps.expires_at:
                ps.status = "expired"
                logger.info("Signal %s expired", ps.id)

        # 1. Auto-flatten at 15:55 ET
        et = bar["ts_utc"].tz_convert("America/New_York")
        if et.hour * 60 + et.minute >= 15 * 60 + 55 and self.broker.positions:
            closed = self.broker.force_flat_all(self.last_bar_close, self.last_bar_ts, "eod_flat")
            for p in closed:
                logger.info("Force flat: pos %s pnl=%.2f", p.id, p.realized_pnl)

        # 2. Process broker bar (stop/target hits)
        self.broker.on_bar(bar)

        # 3. Look for new signal via filter (which also calls strategy + LLM)
        sig = self.filter.on_bar(bar, history)
        if sig is None:
            return

        # 4. Pull LLM decision (last entry in filter.decisions_log)
        last_decision = self.filter.decisions_log[-1] if self.filter.decisions_log else {}
        confidence = float(last_decision.get("confidence", sig.confidence))
        reasoning = str(last_decision.get("reasoning", sig.rationale))[:200]

        # 5. Governor evaluates
        decision = self.governor.evaluate(sig)
        self.signal_log.append({
            "ts": sig.ts_utc.isoformat(),
            "strategy": sig.strategy,
            "side": sig.side.value,
            "entry": sig.entry_price,
            "stop": sig.stop_price,
            "target": sig.target_price,
            "contracts": sig.contracts,
            "confidence": confidence,
            "reasoning": reasoning,
            "governor": decision.to_dict(),
        })
        if not decision.passed:
            return

        # 6. Enqueue for confirmation (or auto-confirm)
        ps = PendingSignal(
            id=str(uuid4())[:8],
            signal=sig,
            created_at=now,
            expires_at=now + timedelta(seconds=self.confirm_window_seconds),
            confidence=confidence,
            reasoning=reasoning,
            governor_decision=decision.to_dict(),
        )
        self.pending.append(ps)
        if self.auto_confirm:
            self.confirm(ps.id)
        else:
            logger.info("Signal pending: %s %s @ %.2f conf=%.2f",
                        ps.id, sig.side.value, sig.entry_price, confidence)

    def confirm(self, pending_id: str) -> dict:
        ps = self._find(pending_id)
        if ps is None:
            return {"error": "not_found"}
        if ps.status != "pending":
            return {"error": f"status={ps.status}"}
        # Re-check governor at confirm time (state may have changed)
        decision = self.governor.evaluate(ps.signal)
        if not decision.passed:
            ps.status = "rejected"
            ps.governor_decision = decision.to_dict()
            return {"error": "governor_blocked_at_confirm", "reasons": decision.reasons}
        # Place bracket at current market (use last_bar_close as proxy)
        fill = self.last_bar_close
        pos = self.broker.place_bracket(ps.signal, fill, self.last_bar_ts or datetime.now(timezone.utc))
        ps.status = "confirmed"
        return {"ok": True, "position_id": pos.id, "fill": fill}

    def reject(self, pending_id: str) -> dict:
        ps = self._find(pending_id)
        if ps is None:
            return {"error": "not_found"}
        ps.status = "rejected"
        return {"ok": True}

    def panic_flatten(self) -> dict:
        closed = self.broker.force_flat_all(self.last_bar_close, self.last_bar_ts or datetime.now(timezone.utc), "panic")
        self.governor.panic_flatten()
        return {"closed": len(closed), "kill_switch": True}

    # ─────────────────────────── Snapshots ──────────────────────────────
    def snapshot(self) -> dict:
        return {
            "governor": self.governor.snapshot(),
            "pending_signals": [self._ps_to_dict(p) for p in self.pending if p.status == "pending"],
            "open_positions": [
                {
                    "id": p.id, "side": p.side.value, "qty": p.qty,
                    "entry": p.entry_fill, "stop": p.stop, "target": p.target,
                    "unrealized": round(p.mark(self.last_bar_close), 2),
                    "strategy": p.signal.strategy,
                } for p in self.broker.positions
            ],
            "recent_trades": [
                {
                    "id": p.id, "strategy": p.signal.strategy, "side": p.side.value,
                    "qty": p.qty, "entry": p.entry_fill, "exit": p.exit_fill,
                    "reason": p.exit_reason, "pnl": round(p.realized_pnl, 2),
                    "entry_ts": p.entry_ts.isoformat() if p.entry_ts else None,
                    "exit_ts": p.exit_ts.isoformat() if p.exit_ts else None,
                } for p in self.broker.closed_trades[-20:]
            ],
            "last_bar_ts": self.last_bar_ts.isoformat() if self.last_bar_ts else None,
            "last_price": self.last_bar_close,
        }

    def recent_signals(self, n: int = 20) -> list:
        return self.signal_log[-n:]

    # ─────────────────────────── Internals ──────────────────────────────
    def _find(self, pending_id: str) -> Optional[PendingSignal]:
        for p in self.pending:
            if p.id == pending_id:
                return p
        return None

    def _ps_to_dict(self, ps: PendingSignal) -> dict:
        sig = ps.signal
        return {
            "id": ps.id,
            "strategy": sig.strategy,
            "side": sig.side.value,
            "entry": sig.entry_price,
            "stop": sig.stop_price,
            "target": sig.target_price,
            "contracts": sig.contracts,
            "risk_usd": round(sig.risk_dollars, 2),
            "reward_usd": round(sig.reward_dollars, 2),
            "rr": round(sig.rr, 2),
            "confidence": ps.confidence,
            "reasoning": ps.reasoning,
            "expires_in_s": max(0, int((ps.expires_at - datetime.now(timezone.utc)).total_seconds())),
            "status": ps.status,
        }

    def _on_trade_closed(self, pos: Position) -> None:
        day = pos.exit_ts.astimezone(_tz("America/New_York")).date() if pos.exit_ts else None
        self.governor.on_trade_closed(pos.realized_pnl, pos.exit_ts, day)
        self.governor.on_position_closed()
        self.trade_log.append({
            "ts": pos.exit_ts.isoformat() if pos.exit_ts else None,
            "id": pos.id, "strategy": pos.signal.strategy,
            "side": pos.side.value, "qty": pos.qty,
            "entry": pos.entry_fill, "exit": pos.exit_fill,
            "reason": pos.exit_reason, "pnl": pos.realized_pnl,
        })
        logger.info("Trade closed %s: %s %.2f", pos.id, pos.exit_reason, pos.realized_pnl)

    def _on_position_opened(self, pos: Position) -> None:
        self.governor.on_position_opened(pos.entry_ts)


def _tz(name: str):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except ImportError:
        import pytz
        return pytz.timezone(name)

"""
Risk Governor — single source of truth for all compliance rules.

Every signal flows through `governor.evaluate(signal) -> Verdict` before any
order can be sent to a broker. Implements all R-* rules from
/app/apex_mnq/docs/01_COMPLIANCE_CONTRACT.md.

Stateful: tracks daily P&L, equity peak (EOD trailing), trades-today,
consecutive losses, kill-switch, news blocks.
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from typing import Optional, List
from enum import Enum
import logging

from apex_mnq.strategies import Signal, Side
from apex_mnq.data import NewsCalendar

logger = logging.getLogger(__name__)


class Verdict(str, Enum):
    PASS = "pass"
    BLOCK = "block"


@dataclass
class GovernorDecision:
    verdict: Verdict
    reasons: List[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.verdict == Verdict.PASS

    def to_dict(self):
        return {"verdict": self.verdict.value, "reasons": self.reasons}


@dataclass
class RiskGovernor:
    """Compliance enforcer. EOD-trail Apex model by default."""
    # Contract constants
    profit_target: float = 3_000.0
    trailing_dd: float = 2_000.0
    max_risk_per_trade: float = 120.0
    daily_stop_loss: float = 400.0
    max_trades_per_day: int = 3
    max_concurrent_positions: int = 1
    max_consecutive_losses: int = 3
    min_hold_seconds: int = 30
    force_flat_minute_of_day_et: int = 15 * 60 + 55   # 15:55 ET
    dd_safety_buffer: float = 600.0
    news_window_min: int = 2
    near_target_warn_buffer: float = 100.0

    # Live state
    realized_pnl: float = 0.0
    eod_peak_balance: float = 0.0
    current_day: Optional[object] = None
    daily_pnl: float = 0.0
    trades_today: int = 0
    consecutive_losses: int = 0
    locked_today: bool = False
    kill_switch: bool = False
    profit_target_hit: bool = False
    open_positions: int = 0
    last_entry_ts: Optional[datetime] = None

    # External services
    news_calendar: Optional[NewsCalendar] = None

    # Audit
    decisions: List[dict] = field(default_factory=list)
    violations: List[dict] = field(default_factory=list)

    # ─────────────────────────── State management ──────────────────────────
    def reset_day(self, day) -> None:
        self.current_day = day
        self.daily_pnl = 0.0
        self.trades_today = 0
        self.consecutive_losses = 0
        self.locked_today = False

    def on_trade_closed(self, net_pnl: float, ts: datetime, day) -> None:
        """Called when a trade is closed (filled exit). Updates state."""
        if self.current_day != day:
            self.reset_day(day)
        self.realized_pnl += net_pnl
        self.daily_pnl += net_pnl
        self.trades_today += 1
        if net_pnl <= 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0

        # Activate locks
        if self.daily_pnl <= -self.daily_stop_loss:
            self.locked_today = True
            self._log_violation("daily_stop_hit",
                                f"daily_pnl={self.daily_pnl:.2f}")
        if self.consecutive_losses >= self.max_consecutive_losses:
            self.locked_today = True
            self.kill_switch = True
            self._log_violation("consecutive_losses",
                                f"streak={self.consecutive_losses}")
        if self.trades_today >= self.max_trades_per_day:
            self.locked_today = True
        if self.realized_pnl >= self.profit_target:
            self.profit_target_hit = True
            self._log_violation("profit_target_hit_lock",
                                f"realized=${self.realized_pnl:.2f}")

    def on_session_close(self, day, ts: datetime) -> None:
        """End-of-day equity snapshot. Updates EOD trail peak."""
        if self.realized_pnl > self.eod_peak_balance:
            self.eod_peak_balance = self.realized_pnl

    def on_position_opened(self, ts: datetime) -> None:
        self.open_positions += 1
        self.last_entry_ts = ts

    def on_position_closed(self) -> None:
        self.open_positions = max(0, self.open_positions - 1)

    def panic_flatten(self) -> None:
        self.kill_switch = True
        self.locked_today = True
        self._log_violation("panic", "manual kill")

    # ─────────────────────────── Evaluate signal ──────────────────────────
    def evaluate(self, signal: Signal) -> GovernorDecision:
        reasons: List[str] = []
        et = signal.ts_utc.astimezone(_tz("America/New_York"))
        day = et.date()
        mod = et.hour * 60 + et.minute

        # 1. Hard locks
        if self.kill_switch:
            reasons.append("R-K: kill switch active")
        if self.profit_target_hit:
            reasons.append("R-R7: profit target hit — eval done, no more trades")
        if self.current_day == day and self.locked_today:
            reasons.append("R-R1/R-R3: locked for the day")

        # 2. Session window
        if mod < 9 * 60 + 31:
            reasons.append("R-S3: first 60s of RTH blocked")
        if mod >= self.force_flat_minute_of_day_et:
            reasons.append(f"R-S2: past 15:55 ET force-flat ({mod} mod)")
        if mod < 9 * 60 + 30 or mod >= 16 * 60:
            reasons.append("R-S1: outside RTH")

        # 3. Risk per trade
        if signal.risk_dollars > self.max_risk_per_trade + 1e-6:
            reasons.append(f"R-R6: signal risk ${signal.risk_dollars:.0f} > max ${self.max_risk_per_trade:.0f}")

        # 4. DD safety buffer
        dd_distance = self.eod_peak_balance + self.profit_target - self.realized_pnl  # not quite; compute properly:
        # Actual EOD-trail headroom: current_realized_pnl - (eod_peak_balance - trailing_dd)
        bust_line = self.eod_peak_balance - self.trailing_dd
        headroom = self.realized_pnl - bust_line
        if headroom < self.dd_safety_buffer:
            reasons.append(
                f"R-R2: DD safety buffer breached (headroom ${headroom:.0f} < ${self.dd_safety_buffer:.0f})"
            )

        # 5. Position limits
        if self.open_positions >= self.max_concurrent_positions:
            reasons.append(f"R-R4: max {self.max_concurrent_positions} concurrent position")

        # 6. Trades-today
        if self.current_day == day and self.trades_today >= self.max_trades_per_day:
            reasons.append(f"R-R3: max {self.max_trades_per_day} trades/day")

        # 7. Min hold (HFT pattern)
        if self.last_entry_ts is not None:
            since = (signal.ts_utc - self.last_entry_ts).total_seconds()
            if 0 < since < self.min_hold_seconds:
                reasons.append(f"R-C4: min hold {self.min_hold_seconds}s violated ({since:.0f}s)")

        # 8. News blackout
        if self.news_calendar is not None:
            blocked, reason = self.news_calendar.is_blocked(signal.ts_utc, self.news_window_min)
            if blocked:
                reasons.append(f"R-N1/N2: {reason}")

        # 9. RR sanity
        if signal.rr < 1.0:
            reasons.append(f"S-1: RR {signal.rr:.2f} below 1.0")

        verdict = Verdict.BLOCK if reasons else Verdict.PASS
        decision = GovernorDecision(verdict=verdict, reasons=reasons)
        self.decisions.append({
            "ts": signal.ts_utc.isoformat(),
            "strategy": signal.strategy,
            "side": signal.side.value,
            "verdict": verdict.value,
            "reasons": reasons,
        })
        if verdict == Verdict.BLOCK:
            self._log_violation("signal_blocked", ", ".join(reasons))
        return decision

    # ─────────────────────────── Snapshot for UI ──────────────────────────
    def snapshot(self) -> dict:
        bust_line = self.eod_peak_balance - self.trailing_dd
        headroom = self.realized_pnl - bust_line
        return {
            "realized_pnl": round(self.realized_pnl, 2),
            "daily_pnl": round(self.daily_pnl, 2),
            "trades_today": self.trades_today,
            "open_positions": self.open_positions,
            "eod_peak": round(self.eod_peak_balance, 2),
            "bust_line": round(bust_line, 2),
            "dd_headroom": round(headroom, 2),
            "profit_target_progress_pct": round(
                100 * self.realized_pnl / self.profit_target, 1
            ),
            "profit_target_hit": self.profit_target_hit,
            "locked_today": self.locked_today,
            "kill_switch": self.kill_switch,
            "current_day": str(self.current_day) if self.current_day else None,
        }

    def _log_violation(self, kind: str, detail: str) -> None:
        self.violations.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "kind": kind,
            "detail": detail,
        })
        logger.warning("[GOVERNOR] %s — %s", kind, detail)


def _tz(name: str):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except ImportError:
        import pytz
        return pytz.timezone(name)

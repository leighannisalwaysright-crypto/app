"""
Apex-compliant backtest engine.

Critical design choice: we simulate the **Apex trailing intraday drawdown**
exactly as it works on a real account — the threshold trails the peak UNREALIZED
equity throughout the day, not just realized P&L. This is what kills most
real Apex traders and what most off-the-shelf backtesters get wrong.

Per-trade execution model:
  * Entry: on the OPEN of the NEXT bar after the signal bar (no look-ahead)
  * Stop:  if a bar's LOW <= stop (long) or HIGH >= stop (short), filled at
           stop + 1 tick slippage (worst case)
  * Target: if reached, filled at exact target (limit order assumption)
  * If both hit in same bar, assume STOP fills first (conservative)
  * Commission: $0.74 round-trip per MNQ contract (Tradovate retail)

Apex DD model:
  * Trailing high watermark of intraday equity (realized + unrealized MTM)
  * DD line = peak - $2,000
  * If equity at any tick <= DD line → ACCOUNT BUST (record + halt)
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List
import logging
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE, MNQ_TICK_VALUE, MNQ_POINT_VALUE
from apex_mnq.strategies import Signal, Side

logger = logging.getLogger(__name__)

COMMISSION_PER_CONTRACT_RT = 0.74
SLIPPAGE_TICKS_STOP = 1
DEFAULT_PROFIT_TARGET = 3_000.0
DEFAULT_TRAILING_DD = 2_000.0


@dataclass
class Trade:
    signal: Signal
    entry_ts: datetime
    entry_fill: float
    exit_ts: Optional[datetime] = None
    exit_fill: Optional[float] = None
    exit_reason: str = ""        # "target" | "stop" | "eod_flat" | "kill_switch"
    pnl: float = 0.0
    commission: float = 0.0

    @property
    def net_pnl(self) -> float:
        return self.pnl - self.commission


@dataclass
class BacktestResult:
    trades: List[Trade] = field(default_factory=list)
    daily_pnl: dict = field(default_factory=dict)        # date -> net pnl
    equity_curve: List[tuple] = field(default_factory=list)  # (ts, equity)
    peak_equity: float = 0.0
    dd_breached: bool = False
    dd_breach_ts: Optional[datetime] = None
    profit_target_hit: bool = False
    profit_target_ts: Optional[datetime] = None

    @property
    def total_net(self) -> float:
        return sum(t.net_pnl for t in self.trades)

    def stats(self) -> dict:
        if not self.trades:
            return {"trades": 0}
        wins = [t for t in self.trades if t.net_pnl > 0]
        losses = [t for t in self.trades if t.net_pnl <= 0]
        gross_win = sum(t.net_pnl for t in wins)
        gross_loss = abs(sum(t.net_pnl for t in losses))
        return {
            "trades": len(self.trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": len(wins) / len(self.trades),
            "gross_win": gross_win,
            "gross_loss": gross_loss,
            "profit_factor": gross_win / gross_loss if gross_loss > 0 else float("inf"),
            "expectancy": self.total_net / len(self.trades),
            "total_net": self.total_net,
            "avg_win": gross_win / max(len(wins), 1),
            "avg_loss": gross_loss / max(len(losses), 1),
            "dd_breached": self.dd_breached,
            "profit_target_hit": self.profit_target_hit,
            "days_traded": len(self.daily_pnl),
        }


@dataclass
class ApexAccount:
    """Live state tracker honoring trailing DD + profit target.

    Supports two DD modes:
      * mode='intraday' — trailing DD on peak intraday unrealized equity (older Apex)
      * mode='eod'      — trailing DD on END-OF-DAY closing equity only
                          (current Apex "EOD Trail" plans — much more forgiving)
    """
    profit_target: float = DEFAULT_PROFIT_TARGET
    trailing_dd: float = DEFAULT_TRAILING_DD
    realized: float = 0.0
    peak_equity: float = 0.0          # for intraday mode: peak unrealized; for eod: peak EOD close
    busted: bool = False
    bust_ts: Optional[datetime] = None
    hit_target: bool = False
    hit_target_ts: Optional[datetime] = None
    # daily-stop tracking (R-R1)
    daily_stop_dollars: float = 400.0
    daily_pnl: float = 0.0
    current_day: Optional[object] = None
    locked_today: bool = False
    trades_today: int = 0
    consecutive_losses: int = 0
    # NEW: DD mode
    mode: str = "eod"                  # 'eod' (default — Apex EOD Trail) or 'intraday'
    eod_peak_balance: float = 0.0     # tracked at session close only
    last_seen_day: Optional[object] = None

    def update_equity(self, unrealized: float, ts: datetime) -> None:
        if self.busted or self.hit_target:
            return
        equity = self.realized + unrealized

        if self.mode == "intraday":
            # Old behavior: trail on intraday peak
            if equity > self.peak_equity:
                self.peak_equity = equity
            dd_line = self.peak_equity - self.trailing_dd
            if equity <= dd_line:
                self.busted = True
                self.bust_ts = ts
        else:
            # EOD mode: trail only on prior EOD peak. Intraday equity doesn't update peak.
            # Bust only triggers at session close (handled in on_session_close).
            pass

        if self.realized >= self.profit_target:
            self.hit_target = True
            self.hit_target_ts = ts

    def on_session_close(self, day, eod_realized: float, ts: datetime) -> None:
        """Called once per trading-day close. Updates EOD peak and checks DD bust."""
        if self.busted or self.hit_target:
            return
        if self.mode != "eod":
            return
        # EOD balance after the day's realized P&L
        eod_balance = eod_realized
        if eod_balance > self.eod_peak_balance:
            self.eod_peak_balance = eod_balance
            self.peak_equity = eod_balance   # mirror for stats
        dd_line = self.eod_peak_balance - self.trailing_dd
        if eod_balance <= dd_line:
            self.busted = True
            self.bust_ts = ts

    def book_trade(self, net_pnl: float, ts: datetime, day) -> None:
        if self.current_day != day:
            self.current_day = day
            self.daily_pnl = 0.0
            self.locked_today = False
            self.trades_today = 0
            self.consecutive_losses = 0
        self.realized += net_pnl
        self.daily_pnl += net_pnl
        self.trades_today += 1
        if net_pnl <= 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0
        if self.daily_pnl <= -self.daily_stop_dollars:
            self.locked_today = True
        if self.consecutive_losses >= 3:
            self.locked_today = True
        if self.trades_today >= 3:
            self.locked_today = True
        if self.realized >= self.profit_target:
            self.hit_target = True
            self.hit_target_ts = ts

    def can_trade(self, day) -> bool:
        if self.busted or self.hit_target:
            return False
        if self.current_day == day and self.locked_today:
            return False
        return True


def _mtm(position_side: Optional[Side], position_qty: int, entry: float, mark: float) -> float:
    if position_side is None or position_qty == 0:
        return 0.0
    direction = 1 if position_side == Side.LONG else -1
    return direction * (mark - entry) * MNQ_POINT_VALUE * position_qty


def run_backtest(
    bars: pd.DataFrame,
    strategy,
    account: Optional[ApexAccount] = None,
    verbose: bool = False,
) -> BacktestResult:
    """Run a single-strategy backtest on RTH-only bars.

    `bars` MUST be sorted by ts_utc ascending and contain only RTH sessions
    (open_30, morning, midday, power_hour, close).
    """
    acct = account or ApexAccount()
    result = BacktestResult()

    # In-flight position state
    pos_side: Optional[Side] = None
    pos_qty: int = 0
    pos_entry: float = 0.0
    pos_stop: float = 0.0
    pos_target: float = 0.0
    pos_signal: Optional[Signal] = None
    pos_entry_ts: Optional[datetime] = None
    pending_entry: Optional[Signal] = None   # set when signal fires; entry at NEXT bar's open

    bars = bars.reset_index(drop=True)
    et_col = bars["ts_utc"].dt.tz_convert("America/New_York")
    day_col = et_col.dt.date
    mod_col = et_col.dt.hour * 60 + et_col.dt.minute
    last_day = None

    for i in range(len(bars)):
        if acct.busted or acct.hit_target:
            break
        bar = bars.iloc[i]
        day = day_col.iloc[i]
        mod = int(mod_col.iloc[i])

        # Detect day boundary → call on_session_close on prior day
        if last_day is not None and day != last_day:
            acct.on_session_close(last_day, acct.realized, bar["ts_utc"].to_pydatetime())
            if acct.busted:
                result.dd_breached = True
                result.dd_breach_ts = acct.bust_ts
                break
        last_day = day

        # 1. Process pending entry from prior bar's signal
        if pending_entry is not None and pos_side is None and acct.can_trade(day):
            entry_fill = float(bar["open"])
            pos_side = pending_entry.side
            pos_qty = pending_entry.contracts
            pos_entry = entry_fill
            pos_stop = pending_entry.stop_price
            pos_target = pending_entry.target_price
            pos_signal = pending_entry
            pos_entry_ts = bar["ts_utc"].to_pydatetime()
            pending_entry = None

        # 2. Manage open position — check stop/target on THIS bar's range
        if pos_side is not None:
            hit_stop = False
            hit_target = False
            if pos_side == Side.LONG:
                hit_stop = bar["low"] <= pos_stop
                hit_target = bar["high"] >= pos_target
            else:
                hit_stop = bar["high"] >= pos_stop
                hit_target = bar["low"] <= pos_target

            # Force flat at 15:55 ET
            force_flat = (mod >= 15 * 60 + 55)

            exit_fill = None
            exit_reason = ""
            if hit_stop:
                slip = SLIPPAGE_TICKS_STOP * MNQ_TICK_SIZE
                exit_fill = pos_stop - slip if pos_side == Side.LONG else pos_stop + slip
                exit_reason = "stop"
            elif hit_target:
                exit_fill = pos_target
                exit_reason = "target"
            elif force_flat:
                exit_fill = float(bar["close"])
                exit_reason = "eod_flat"

            if exit_fill is not None:
                direction = 1 if pos_side == Side.LONG else -1
                pnl = direction * (exit_fill - pos_entry) * MNQ_POINT_VALUE * pos_qty
                commission = COMMISSION_PER_CONTRACT_RT * pos_qty
                trade = Trade(
                    signal=pos_signal,
                    entry_ts=pos_entry_ts,
                    entry_fill=pos_entry,
                    exit_ts=bar["ts_utc"].to_pydatetime(),
                    exit_fill=exit_fill,
                    exit_reason=exit_reason,
                    pnl=pnl,
                    commission=commission,
                )
                result.trades.append(trade)
                acct.book_trade(trade.net_pnl, trade.exit_ts, day)
                result.daily_pnl[day] = result.daily_pnl.get(day, 0.0) + trade.net_pnl
                pos_side = None
                pos_qty = 0
                pos_signal = None

        # 3. Mark equity (use bar close as fair MTM) + check Apex DD
        unrealized = _mtm(pos_side, pos_qty, pos_entry, float(bar["close"]))
        acct.update_equity(unrealized, bar["ts_utc"].to_pydatetime())
        result.equity_curve.append((bar["ts_utc"], acct.realized + unrealized))

        if acct.busted:
            result.dd_breached = True
            result.dd_breach_ts = acct.bust_ts
            # force-flat any open position at this bar
            if pos_side is not None:
                direction = 1 if pos_side == Side.LONG else -1
                exit_fill = float(bar["close"])
                pnl = direction * (exit_fill - pos_entry) * MNQ_POINT_VALUE * pos_qty
                commission = COMMISSION_PER_CONTRACT_RT * pos_qty
                trade = Trade(signal=pos_signal, entry_ts=pos_entry_ts,
                              entry_fill=pos_entry, exit_ts=bar["ts_utc"].to_pydatetime(),
                              exit_fill=exit_fill, exit_reason="dd_bust",
                              pnl=pnl, commission=commission)
                result.trades.append(trade)
                acct.realized += trade.net_pnl
            break

        # 4. Look for new signal (only if flat and can trade today)
        if pos_side is None and pending_entry is None and acct.can_trade(day):
            sig = strategy.on_bar(bar, bars.iloc[: i + 1])
            if sig is not None:
                pending_entry = sig
                if verbose:
                    logger.info("signal %s @ %s", sig.strategy, sig.ts_utc)

    result.peak_equity = acct.peak_equity
    result.profit_target_hit = acct.hit_target
    result.profit_target_ts = acct.hit_target_ts
    return result

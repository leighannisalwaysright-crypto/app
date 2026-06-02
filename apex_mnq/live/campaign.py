"""
Campaign mode — orchestrates a formal multi-day paper-trade campaign.

Differs from a plain replay in that it:
  1. Drives day-by-day instead of bar-by-bar continuously
  2. Calls the EOD journal analyst after each trading day completes
  3. Aggregates daily stats into a campaign-level ledger
  4. Generates a final markdown report when done
  5. Tracks "would this have passed the Apex eval?" with realistic 22-trading-day cap

Usage from API: POST /api/campaign/start with {start, end, min_conf}
"""
from __future__ import annotations
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, List
import json
import pandas as pd

from apex_mnq.data import load_mnq
from apex_mnq.llm import LLMTradeFilterV2, build_default_composite, journal_analyst
from apex_mnq.risk import RiskGovernor
from apex_mnq.execution import PaperBroker
from .engine import LiveEngine

logger = logging.getLogger(__name__)

CAMPAIGN_DIR = Path("/app/apex_mnq/journal/campaigns")
CAMPAIGN_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class DayResult:
    day: str
    trades: int
    signals_seen: int
    signals_taken: int
    daily_pnl: float
    cum_pnl: float
    eod_peak: float
    dd_headroom: float
    win_rate: float
    journal_review: str = ""


@dataclass
class CampaignRunner:
    start: str
    end: str
    min_confidence: float = 0.7
    speed: float = 200.0
    auto_confirm: bool = True

    engine: LiveEngine = field(default=None)
    days_completed: List[DayResult] = field(default_factory=list)
    status: str = "idle"
    _running: bool = False
    _task: Optional[asyncio.Task] = None
    final_report: str = ""
    apex_outcome: str = "pending"   # 'pass' | 'bust' | 'timeout'

    def __post_init__(self):
        if self.engine is None:
            governor = RiskGovernor()
            broker = PaperBroker()
            base = build_default_composite()
            filt = LLMTradeFilterV2(base, min_confidence=self.min_confidence, use_cache=True)
            self.engine = LiveEngine(governor=governor, broker=broker, filter=filt,
                                     require_confirm=False, auto_confirm=True)

    def progress(self) -> dict:
        cum_pnl = self.engine.governor.realized_pnl if self.engine else 0
        return {
            "status": self.status,
            "start": self.start,
            "end": self.end,
            "days_completed": len(self.days_completed),
            "cum_pnl": round(cum_pnl, 2),
            "current_day": self.days_completed[-1].day if self.days_completed else None,
            "apex_outcome": self.apex_outcome,
        }

    async def run(self):
        self.status = "loading"
        self._running = True
        bars = load_mnq(self.start, self.end, rth_only=True).reset_index(drop=True)
        bars["day"] = bars["ts_utc"].dt.tz_convert("America/New_York").dt.date
        days = sorted(bars["day"].unique())
        if len(days) > 22:
            days = days[:22]   # Apex 22-trading-day cap

        self.status = "running"
        history_buffer = []
        APEX_PROFIT_TARGET = 3000.0
        for day in days:
            if not self._running:
                break
            day_bars = bars[bars["day"] == day]
            day_signals_before = len(self.engine.signal_log)
            day_trades_before = len(self.engine.trade_log)
            daily_pnl_before = self.engine.governor.realized_pnl

            for i in range(len(day_bars)):
                bar = day_bars.iloc[i]
                history_buffer.append(bar)
                history_df = pd.DataFrame(history_buffer)
                try:
                    await self.engine.on_bar(bar, history_df)
                except Exception as e:
                    logger.exception("on_bar failed: %s", e)
                # Small async yield (no real sleep — campaign mode runs as fast as LLM allows)
                await asyncio.sleep(0)

            # Day boundary: force-flat, session close
            if self.engine.broker.positions:
                last_bar = day_bars.iloc[-1]
                self.engine.broker.force_flat_all(
                    float(last_bar["close"]),
                    last_bar["ts_utc"].to_pydatetime() if hasattr(last_bar["ts_utc"], 'to_pydatetime') else last_bar["ts_utc"],
                    "eod_flat",
                )
            self.engine.governor.on_session_close(day, datetime.now(timezone.utc))
            # Per-day journal review
            day_trades_after = self.engine.trade_log[day_trades_before:]
            day_signals_after = self.engine.signal_log[day_signals_before:]
            gov_state = self.engine.governor.snapshot()
            fstats = self.engine.filter.summary() if self.engine.filter else {}
            review = ""
            try:
                review = await journal_analyst.generate_and_save(
                    str(day), day_trades_after, day_signals_after, gov_state, fstats
                )
            except Exception as e:
                review = f"# {day} (journal generation failed: {e})"

            daily_pnl = self.engine.governor.realized_pnl - daily_pnl_before
            wins = sum(1 for t in day_trades_after if t.get("pnl", 0) > 0)
            wr = wins / max(len(day_trades_after), 1)
            self.days_completed.append(DayResult(
                day=str(day),
                trades=len(day_trades_after),
                signals_seen=len(day_signals_after),
                signals_taken=len([t for t in day_trades_after]),
                daily_pnl=round(daily_pnl, 2),
                cum_pnl=round(self.engine.governor.realized_pnl, 2),
                eod_peak=round(self.engine.governor.eod_peak_balance, 2),
                dd_headroom=round(gov_state["dd_headroom"], 2),
                win_rate=wr,
                journal_review=review,
            ))

            # Check Apex outcomes
            if self.engine.governor.profit_target_hit:
                self.apex_outcome = "pass"
                logger.info("CAMPAIGN: PASSED on day %s (cum_pnl=%.2f)", day, self.engine.governor.realized_pnl)
                break
            if self.engine.governor.kill_switch or gov_state["dd_headroom"] <= 0:
                self.apex_outcome = "bust"
                logger.info("CAMPAIGN: BUST on day %s", day)
                break

        if self.apex_outcome == "pending":
            if self.engine.governor.realized_pnl >= APEX_PROFIT_TARGET:
                self.apex_outcome = "pass"
            else:
                self.apex_outcome = "timeout"

        self.final_report = self._build_report()
        self._save()
        self.status = "complete"
        self._running = False

    def start_background(self):
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self.run())

    def stop(self):
        self._running = False
        self.status = "stopped"

    def _build_report(self) -> str:
        if not self.days_completed:
            return "# Campaign Report\n\n_No days completed._"
        d0, dN = self.days_completed[0], self.days_completed[-1]
        n = len(self.days_completed)
        total_trades = sum(d.trades for d in self.days_completed)
        total_signals = sum(d.signals_seen for d in self.days_completed)
        total_pnl = dN.cum_pnl
        wins = sum(1 for d in self.days_completed if d.daily_pnl > 0)
        losses = sum(1 for d in self.days_completed if d.daily_pnl < 0)
        flats = n - wins - losses
        best = max(self.days_completed, key=lambda d: d.daily_pnl)
        worst = min(self.days_completed, key=lambda d: d.daily_pnl)
        outcome_emoji = {"pass": "✅", "bust": "💥", "timeout": "⏳"}.get(self.apex_outcome, "—")

        lines = [
            f"# Apex MNQ Paper-Trade Campaign Report",
            "",
            f"**Window:** {self.start} → {self.end}  |  **Days run:** {n}",
            f"**Outcome:** {outcome_emoji} **{self.apex_outcome.upper()}**",
            "",
            "## Aggregate stats",
            "",
            f"| Metric | Value |",
            f"|---|---|",
            f"| Total P&L | ${total_pnl:+,.2f} |",
            f"| Profit target | $3,000 |",
            f"| Target progress | {100*total_pnl/3000:.1f}% |",
            f"| Total trades | {total_trades} |",
            f"| Total signals seen | {total_signals} |",
            f"| Days profitable | {wins} / {n} ({100*wins/n:.0f}%) |",
            f"| Days losing | {losses} / {n} |",
            f"| Days flat | {flats} / {n} |",
            f"| Best day | {best.day} (+${best.daily_pnl:.2f}) |",
            f"| Worst day | {worst.day} (${worst.daily_pnl:.2f}) |",
            f"| Final EOD peak | ${dN.eod_peak:.2f} |",
            f"| Final DD headroom | ${dN.dd_headroom:.2f} |",
            "",
            "## Day-by-day ledger",
            "",
            "| Day | Signals | Trades | Win% | Daily P&L | Cum P&L | DD HR |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for d in self.days_completed:
            lines.append(
                f"| {d.day} | {d.signals_seen} | {d.trades} | {d.win_rate*100:.0f}% | "
                f"${d.daily_pnl:+.2f} | ${d.cum_pnl:+.2f} | ${d.dd_headroom:+.0f} |"
            )

        # Mini ASCII equity curve
        lines += ["", "## Equity curve (per-day cumulative)", "", "```"]
        eq = [d.cum_pnl for d in self.days_completed]
        if eq:
            lo, hi = min(eq + [0]), max(eq + [3000])
            span = hi - lo if hi > lo else 1
            for d in self.days_completed:
                pos = int(40 * (d.cum_pnl - lo) / span)
                bar = "·" * pos + "▌" + " " * (40 - pos)
                lines.append(f"{d.day} {bar} ${d.cum_pnl:+8.2f}")
        lines.append("```")

        # Daily journal summaries
        lines += ["", "## Daily Claude journals", ""]
        for d in self.days_completed:
            lines.append(f"### {d.day}")
            lines.append("")
            lines.append(d.journal_review or "_(no review)_")
            lines.append("")

        return "\n".join(lines)

    def _save(self) -> Path:
        fname = f"campaign_{self.start}_to_{self.end}.md"
        p = CAMPAIGN_DIR / fname
        p.write_text(self.final_report)
        # Also save ledger as JSON
        ledger = {
            "start": self.start, "end": self.end,
            "outcome": self.apex_outcome,
            "days": [
                {
                    "day": d.day, "trades": d.trades, "signals_seen": d.signals_seen,
                    "daily_pnl": d.daily_pnl, "cum_pnl": d.cum_pnl,
                    "eod_peak": d.eod_peak, "dd_headroom": d.dd_headroom,
                    "win_rate": d.win_rate,
                } for d in self.days_completed
            ],
        }
        (CAMPAIGN_DIR / f"campaign_{self.start}_to_{self.end}.json").write_text(json.dumps(ledger, indent=2))
        return p

"""
EOD Journal Analyst — Claude reviews each day's trades + signals + decisions
and produces a coaching summary. Saved to /app/apex_mnq/journal/daily_summary.md
"""
from __future__ import annotations
import asyncio
import json
import logging
from datetime import datetime, date, timezone
from pathlib import Path
from typing import Optional
from .client import ask_claude

logger = logging.getLogger(__name__)

JOURNAL_DIR = Path("/app/apex_mnq/journal")
JOURNAL_DIR.mkdir(parents=True, exist_ok=True)

SYSTEM_PROMPT = """You are a senior prop-trading coach reviewing one day of \
MNQ futures trading by an AI-assisted system targeting the Apex $50K \
evaluation ($3K target, $2K EOD trail DD).

Your job: produce a SHORT (max 200 words), HONEST, ACTIONABLE end-of-day review.

Sections to cover:
  1. **Day verdict** — 1 sentence: was the day good, bad, neutral?
  2. **What worked** — 1-2 specific things (a strategy that won, a filter that correctly skipped)
  3. **What missed** — 1-2 things (skipped signals that should've been taken, taken signals that should've been skipped, time-of-day mistakes)
  4. **Tune for tomorrow** — 1 SPECIFIC, MECHANICAL adjustment (e.g., "raise vwap_continuation bias threshold to 70%", or "skip first 30 min on Wednesdays")
  5. **DD status** — current distance to bust line + days estimated to target

Be DIRECT. No fluff. No "consider exploring". Use trader vocabulary.

Output format: plain markdown, no code blocks."""


async def generate_daily_review(
    day: str,
    trades: list,
    signals: list,
    governor_state: dict,
    filter_stats: Optional[dict] = None,
) -> str:
    """Generate one day's coaching review. Returns markdown string."""
    trades_summary = "\n".join([
        f"  - {t.get('side', '?')} x{t.get('qty', 1)} {t.get('strategy', '?')} "
        f"entry={t.get('entry')} exit={t.get('exit')} reason={t.get('reason')} "
        f"pnl=${t.get('pnl', 0):.2f}"
        for t in trades
    ]) or "  (no trades)"

    # Aggregate signal decisions by passed/skipped + strategy
    sig_summary = {"passed_taken": 0, "passed_rejected": 0, "blocked": 0, "by_strategy": {}}
    sample_skipped = []
    for s in signals:
        g = s.get("governor", {})
        if g.get("verdict") == "pass":
            sig_summary["passed_taken"] += 1
        else:
            sig_summary["blocked"] += 1
        strat = s.get("strategy", "?")
        sig_summary["by_strategy"][strat] = sig_summary["by_strategy"].get(strat, 0) + 1
        if g.get("verdict") != "pass" and len(sample_skipped) < 5:
            sample_skipped.append(f"    - {s.get('side')} {strat} @ {s.get('entry')}: {', '.join(g.get('reasons', [])[:2])}")

    user = f"""TRADING DAY: {day}

CONTEXT
═══════
Account state at EOD:
  Realized P&L (cumulative):  ${governor_state.get('realized_pnl', 0):.2f}
  Daily P&L:                  ${governor_state.get('daily_pnl', 0):.2f}
  EOD peak balance:           ${governor_state.get('eod_peak', 0):.2f}
  Bust line:                  ${governor_state.get('bust_line', 0):.2f}
  DD headroom:                ${governor_state.get('dd_headroom', 0):.2f}
  Target progress:            {governor_state.get('profit_target_progress_pct', 0):.1f}%
  Trades today:               {governor_state.get('trades_today', 0)}

TRADES TAKEN ({len(trades)})
═══════
{trades_summary}

SIGNALS ({len(signals)} total)
═══════
  Passed governor & taken: {sig_summary['passed_taken']}
  Blocked by governor/LLM: {sig_summary['blocked']}
  By strategy: {sig_summary['by_strategy']}

Sample blocked signals:
{chr(10).join(sample_skipped) if sample_skipped else '  (none)'}

LLM FILTER STATS
═══════
{json.dumps(filter_stats or {}, indent=2)}

Write the EOD review now."""

    resp = await ask_claude(SYSTEM_PROMPT, user, max_tokens=600)
    review = resp.get("raw", "").strip()
    if not review or "error" in resp:
        return f"# {day} EOD Review\n\n_LLM review unavailable: {resp.get('error', 'no output')}_\n"
    return f"# {day} EOD Review\n\n{review}\n"


def save_review(day: str, content: str) -> Path:
    safe = day.replace("/", "-")
    p = JOURNAL_DIR / f"daily_{safe}.md"
    p.write_text(content)
    # Also overwrite latest pointer
    (JOURNAL_DIR / "latest.md").write_text(content)
    return p


def load_latest() -> Optional[str]:
    p = JOURNAL_DIR / "latest.md"
    return p.read_text() if p.exists() else None


def load_for_day(day: str) -> Optional[str]:
    safe = day.replace("/", "-")
    p = JOURNAL_DIR / f"daily_{safe}.md"
    return p.read_text() if p.exists() else None


async def generate_and_save(day: str, trades, signals, gov_state, filter_stats=None) -> str:
    review = await generate_daily_review(day, trades, signals, gov_state, filter_stats)
    save_review(day, review)
    return review

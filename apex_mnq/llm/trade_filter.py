"""
Trade filter — wraps a base strategy with an LLM gate (Claude Sonnet 4.5).

Conservative filter: only takes signals when Claude returns TAKE with
confidence >= MIN_CONFIDENCE. Falls back to SKIP on any LLM error or parse failure.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from typing import Optional
import logging
import pandas as pd

from apex_mnq.strategies import Signal
from .client import ask_claude_sync, get_stats
from .context_builder import SYSTEM_PROMPT, build_user_prompt

logger = logging.getLogger(__name__)


@dataclass
class LLMFilterDecision:
    take: bool
    confidence: float
    reasoning: str
    raw: str = ""


class LLMTradeFilter:
    """Wrap a base strategy. Forward signals through Claude for accept/reject."""
    MIN_CONFIDENCE = 0.7
    name = "vwap_continuation_llm"

    def __init__(self, base_strategy, min_confidence: float = MIN_CONFIDENCE,
                 use_cache: bool = True):
        self.base = base_strategy
        self.min_confidence = min_confidence
        self.use_cache = use_cache
        self.kept = 0
        self.skipped = 0
        self.errors = 0
        self.decisions_log: list = []

    def reset_daily(self, day: datetime) -> None:
        self.base.reset_daily(day)

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        sig = self.base.on_bar(bar, history)
        if sig is None:
            return None
        decision = self._evaluate(sig, history)
        self.decisions_log.append({
            "ts": sig.ts_utc, "side": sig.side.value, "entry": sig.entry_price,
            "take": decision.take, "confidence": decision.confidence,
            "reasoning": decision.reasoning,
        })
        if decision.take and decision.confidence >= self.min_confidence:
            self.kept += 1
            return sig
        self.skipped += 1
        return None

    def _evaluate(self, sig: Signal, history: pd.DataFrame) -> LLMFilterDecision:
        # Get prior-day close: last bar of yesterday
        day_today = pd.Timestamp(sig.ts_utc).tz_convert("America/New_York").date()
        today_bars = history[history["ts_utc"].dt.tz_convert("America/New_York").dt.date == day_today]
        prior_bars = history[history["ts_utc"].dt.tz_convert("America/New_York").dt.date < day_today]
        prior_close = float(prior_bars["close"].iloc[-1]) if len(prior_bars) else None
        try:
            user_prompt = build_user_prompt(sig, today_bars, prior_close)
        except Exception as e:
            logger.warning("context build failed: %s", e)
            self.errors += 1
            return LLMFilterDecision(False, 0.0, f"context error: {e}")

        try:
            resp = ask_claude_sync(SYSTEM_PROMPT, user_prompt, use_cache=self.use_cache)
        except Exception as e:
            self.errors += 1
            return LLMFilterDecision(False, 0.0, f"llm error: {e}", raw="")

        decision_str = str(resp.get("decision", "")).upper()
        confidence = float(resp.get("confidence", 0.0) or 0.0)
        reasoning = str(resp.get("reasoning", ""))[:140]
        take = decision_str == "TAKE"
        return LLMFilterDecision(take=take, confidence=confidence,
                                  reasoning=reasoning, raw=resp.get("raw", "")[:300])

    def summary(self) -> dict:
        total = self.kept + self.skipped
        s = get_stats()
        return {
            "signals_seen": total,
            "kept": self.kept,
            "skipped": self.skipped,
            "errors": self.errors,
            "take_rate": self.kept / max(total, 1),
            "llm_calls": s.calls,
            "llm_cache_hits": s.cache_hits,
            "llm_failures": s.failures,
            "avg_latency_s": s.total_latency_s / max(s.calls, 1),
        }

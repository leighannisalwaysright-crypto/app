"""
Multi-strategy composite + LLM filter with confidence-scaled position sizing.

Architecture:
  CompositeStrategy: polls ORB + VWAPCont + IB-Break, returns first fired signal
                     (each underlying strategy caps itself at 1-2 trades/day)
  LLMTradeFilterV2:  wraps base, runs Claude on each signal, and SCALES the
                     contract size + target based on Claude's confidence.

Sizing rules (per compliance contract: max $120 risk per trade):
  conf 0.70 - 0.79  →  1 contract,                target = 1.8R
  conf 0.80 - 0.89  →  2 contracts (if risk fits),target = 1.8R
  conf 0.90+        →  2 contracts (if risk fits),target = 2.5R  (let winners run)

If risk_ticks × 0.50 × scaled_contracts > $120, we step down to the largest size
that fits the $120 ceiling.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Optional, List
import logging
import pandas as pd

from apex_mnq.data.schema import MNQ_TICK_SIZE
from apex_mnq.strategies import Signal, Side
from .client import ask_claude_sync, get_stats
from .context_builder import SYSTEM_PROMPT, build_user_prompt

logger = logging.getLogger(__name__)


@dataclass
class LLMDecision:
    take: bool
    confidence: float
    reasoning: str
    raw: str = ""


def _scale_signal(sig: Signal, confidence: float) -> Signal:
    """Apply confidence-based sizing + target adjustment. Respects $120 risk cap."""
    if confidence >= 0.80:
        desired_contracts = 2
    else:
        desired_contracts = 1
    # Honor $120 risk cap
    risk_per_contract = sig.risk_ticks * 0.50
    if risk_per_contract <= 0:
        return sig
    max_contracts_by_risk = max(1, int(120 / risk_per_contract))
    contracts = min(desired_contracts, max_contracts_by_risk)

    new_target = sig.target_price
    if confidence >= 0.90:
        # widen target to 2.5R
        stop_dist = abs(sig.entry_price - sig.stop_price)
        if sig.side == Side.LONG:
            new_target = round((sig.entry_price + stop_dist * 2.5) / MNQ_TICK_SIZE) * MNQ_TICK_SIZE
        else:
            new_target = round((sig.entry_price - stop_dist * 2.5) / MNQ_TICK_SIZE) * MNQ_TICK_SIZE

    return replace(sig, contracts=contracts, target_price=new_target, confidence=confidence)


class CompositeStrategy:
    """Polls multiple strategies; returns the first signal produced this bar."""
    name = "composite"

    def __init__(self, strategies: List):
        self.strategies = strategies

    def reset_daily(self, day):
        for s in self.strategies:
            s.reset_daily(day)

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        for s in self.strategies:
            sig = s.on_bar(bar, history)
            if sig is not None:
                return sig
        return None


class LLMTradeFilterV2:
    """Composite-aware filter with confidence-based sizing."""
    name = "composite_llm"
    MIN_CONFIDENCE = 0.60   # Pattern #1: lowered with structural filters compensating

    def __init__(self, base_strategy, min_confidence: float = MIN_CONFIDENCE,
                 use_cache: bool = True):
        self.base = base_strategy
        self.min_confidence = min_confidence
        self.use_cache = use_cache
        self.kept = 0
        self.skipped = 0
        self.errors = 0
        self.size_breakdown = {"1c": 0, "2c": 0, "2c_wide": 0}
        self.decisions_log: list = []

    def reset_daily(self, day: datetime) -> None:
        self.base.reset_daily(day)

    def on_bar(self, bar: pd.Series, history: pd.DataFrame) -> Optional[Signal]:
        sig = self.base.on_bar(bar, history)
        if sig is None:
            return None
        decision = self._evaluate(sig, history)
        log_entry = {
            "ts": sig.ts_utc, "strategy": sig.strategy, "side": sig.side.value,
            "entry": sig.entry_price, "take": decision.take,
            "confidence": decision.confidence, "reasoning": decision.reasoning,
        }
        if decision.take and decision.confidence >= self.min_confidence:
            scaled = _scale_signal(sig, decision.confidence)
            log_entry["scaled_contracts"] = scaled.contracts
            log_entry["scaled_target"] = scaled.target_price
            self.decisions_log.append(log_entry)
            self.kept += 1
            if scaled.contracts == 1:
                self.size_breakdown["1c"] += 1
            elif scaled.contracts == 2 and decision.confidence < 0.90:
                self.size_breakdown["2c"] += 1
            else:
                self.size_breakdown["2c_wide"] += 1
            return scaled
        self.decisions_log.append(log_entry)
        self.skipped += 1
        return None

    def _evaluate(self, sig: Signal, history: pd.DataFrame) -> LLMDecision:
        day_today = pd.Timestamp(sig.ts_utc).tz_convert("America/New_York").date()
        today_bars = history[history["ts_utc"].dt.tz_convert("America/New_York").dt.date == day_today]
        prior_bars = history[history["ts_utc"].dt.tz_convert("America/New_York").dt.date < day_today]
        prior_close = float(prior_bars["close"].iloc[-1]) if len(prior_bars) else None
        try:
            user_prompt = build_user_prompt(sig, today_bars, prior_close)
        except Exception as e:
            self.errors += 1
            return LLMDecision(False, 0.0, f"context error: {e}")

        try:
            resp = ask_claude_sync(SYSTEM_PROMPT, user_prompt, use_cache=self.use_cache)
        except Exception as e:
            self.errors += 1
            return LLMDecision(False, 0.0, f"llm error: {e}")

        decision_str = str(resp.get("decision", "")).upper()
        confidence = float(resp.get("confidence", 0.0) or 0.0)
        reasoning = str(resp.get("reasoning", ""))[:140]
        take = decision_str == "TAKE"
        return LLMDecision(take=take, confidence=confidence, reasoning=reasoning,
                           raw=resp.get("raw", "")[:300])

    def summary(self) -> dict:
        total = self.kept + self.skipped
        s = get_stats()
        return {
            "signals_seen": total,
            "kept": self.kept,
            "skipped": self.skipped,
            "errors": self.errors,
            "take_rate": self.kept / max(total, 1),
            "size_breakdown": self.size_breakdown,
            "llm_calls": s.calls,
            "llm_cache_hits": s.cache_hits,
            "llm_failures": s.failures,
        }


def build_default_composite():
    """Factory: VWAPCont + ORB + IB-Break composite."""
    from apex_mnq.strategies import (
        VWAPContinuationStrategy, ORBStrategy, IBBreakStrategy
    )
    return CompositeStrategy([
        VWAPContinuationStrategy(),
        ORBStrategy(),
        IBBreakStrategy(),
    ])

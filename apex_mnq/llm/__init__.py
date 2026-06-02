"""LLM layer."""
from .client import ask_claude, ask_claude_sync, get_stats, reset_stats
from .trade_filter import LLMTradeFilter, LLMFilterDecision
from .composite_filter import (
    LLMTradeFilterV2, CompositeStrategy, build_default_composite, _scale_signal,
)
from .context_builder import SYSTEM_PROMPT, build_user_prompt
from . import journal_analyst
from . import pattern_aggregator

__all__ = [
    "ask_claude", "ask_claude_sync", "get_stats", "reset_stats",
    "LLMTradeFilter", "LLMFilterDecision",
    "LLMTradeFilterV2", "CompositeStrategy", "build_default_composite",
    "SYSTEM_PROMPT", "build_user_prompt",
    "journal_analyst", "pattern_aggregator",
]

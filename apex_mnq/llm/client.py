"""
Thin async wrapper around emergentintegrations LlmChat for Claude Sonnet 4.5.

Adds:
  * Disk-cache by SHA1 of (system, user) — critical for backtests where the
    same signal context appears repeatedly during walk-forward.
  * Synchronous helper `ask_claude_sync()` for use inside the bar-loop backtester.
  * JSON-mode parsing with safe fallback (asks model to wrap in <json>...</json>).
  * Per-call token cost tracking aggregated in a global counter.
"""
from __future__ import annotations
import asyncio
import hashlib
import json
import os
import re
import time
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")

logger = logging.getLogger(__name__)

CACHE_DIR = Path("/app/apex_mnq/llm/.cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_MODEL = "claude-sonnet-4-5-20250929"
DEFAULT_PROVIDER = "anthropic"


@dataclass
class LLMStats:
    calls: int = 0
    cache_hits: int = 0
    failures: int = 0
    total_latency_s: float = 0.0


_STATS = LLMStats()


def get_stats() -> LLMStats:
    return _STATS


def reset_stats() -> None:
    global _STATS
    _STATS = LLMStats()


def _hash_prompt(system: str, user: str, model: str) -> str:
    h = hashlib.sha1()
    h.update(model.encode())
    h.update(b"\0")
    h.update(system.encode())
    h.update(b"\0")
    h.update(user.encode())
    return h.hexdigest()


def _cache_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def _read_cache(key: str) -> Optional[dict]:
    p = _cache_path(key)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def _write_cache(key: str, value: dict) -> None:
    _cache_path(key).write_text(json.dumps(value))


def _extract_json(text: str) -> Optional[dict]:
    """Try multiple strategies to pull a JSON object from model output."""
    # Strategy 1: fenced ```json ... ```
    m = re.search(r"```json\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    # Strategy 2: <json>...</json>
    m = re.search(r"<json>(.*?)</json>", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    # Strategy 3: first {...} object
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return None


async def ask_claude(
    system: str,
    user: str,
    model: str = DEFAULT_MODEL,
    provider: str = DEFAULT_PROVIDER,
    session_id: Optional[str] = None,
    use_cache: bool = True,
    max_tokens: int = 1024,
) -> dict:
    """Send a single (system, user) prompt to Claude, parse JSON response.

    Returns dict with at least key 'raw' (full text). If the model returned a
    valid JSON object, those keys are merged in at top level.
    """
    cache_key = _hash_prompt(system, user, model)
    if use_cache:
        cached = _read_cache(cache_key)
        if cached is not None:
            _STATS.cache_hits += 1
            return cached

    api_key = os.environ.get("EMERGENT_LLM_KEY")
    if not api_key:
        raise RuntimeError("EMERGENT_LLM_KEY not set in environment")

    from emergentintegrations.llm.chat import LlmChat, UserMessage
    chat = LlmChat(
        api_key=api_key,
        session_id=session_id or cache_key[:16],
        system_message=system,
    ).with_model(provider, model)

    t0 = time.time()
    try:
        response = await chat.send_message(UserMessage(text=user))
        elapsed = time.time() - t0
        _STATS.calls += 1
        _STATS.total_latency_s += elapsed
    except Exception as e:
        _STATS.failures += 1
        logger.warning("LLM call failed: %s", e)
        return {"raw": "", "error": str(e), "decision": "SKIP", "confidence": 0.0,
                "reasoning": f"LLM error: {e}"}

    raw_text = response if isinstance(response, str) else str(response)
    parsed = _extract_json(raw_text) or {}
    result = {"raw": raw_text, **parsed}
    if use_cache:
        _write_cache(cache_key, result)
    return result


def ask_claude_sync(system: str, user: str, **kwargs) -> dict:
    """Synchronous convenience wrapper for use inside backtest loops."""
    try:
        loop = asyncio.get_running_loop()
        # If running inside an existing loop, run in a new one in a thread
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, ask_claude(system, user, **kwargs)).result()
    except RuntimeError:
        return asyncio.run(ask_claude(system, user, **kwargs))

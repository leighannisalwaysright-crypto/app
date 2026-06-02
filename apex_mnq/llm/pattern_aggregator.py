"""
Pattern aggregator — reads all daily Claude journal markdown files and
extracts/groups the "Tune for tomorrow" suggestions into a ranked list.

This is the compounding improvement loop: every paper-trade day adds one
specific tuning idea → after 10-15 days, we have a real evidence-based
backlog of strategy enhancements.
"""
from __future__ import annotations
import asyncio
import json
import re
from pathlib import Path
from typing import List, Dict
from .client import ask_claude

JOURNAL_DIR = Path("/app/apex_mnq/journal")


SYSTEM_PROMPT = """You are a senior algo-trading research lead. You are given \
a list of "Tune for tomorrow" suggestions from N daily reviews of an MNQ \
paper-trading bot. Group similar suggestions, count frequency, and rank the \
top 5 evidence-based improvements by expected lift on Apex eval pass-rate.

For each, output:
  - Title (5-8 words)
  - Frequency (N reviews mention this or a near-variant)
  - Concrete code/config change that implements it
  - Expected impact: "high" | "medium" | "low"

Output strict JSON only:

<json>
{
  "patterns": [
    {
      "title": "...",
      "frequency": 5,
      "implementation": "specific code/config change",
      "impact": "high"
    }
  ],
  "meta_observation": "one sentence on overall pattern across reviews"
}
</json>
"""


def _extract_tune_lines(markdown: str) -> List[str]:
    """Extract the actionable lines from a daily review's 'Tune for tomorrow' section."""
    out: List[str] = []
    in_section = False
    for line in markdown.splitlines():
        stripped = line.strip()
        low = stripped.lower()
        if any(k in low for k in ("tune for tomorrow", "tune for next", "## tune")):
            in_section = True
            continue
        if in_section:
            if stripped.startswith("##") or stripped.startswith("# "):
                in_section = False
                continue
            if stripped and not stripped.startswith(("-", "*", ">")):
                out.append(stripped)
            elif stripped.startswith(("-", "*")):
                cleaned = re.sub(r"^[-*]\s*\**", "", stripped).strip("* ")
                if cleaned:
                    out.append(cleaned)
    return out


def collect_all_tune_lines() -> Dict[str, List[str]]:
    """Walk journal dir, collect tune-lines per day file."""
    out: Dict[str, List[str]] = {}
    if not JOURNAL_DIR.exists():
        return out
    for f in sorted(JOURNAL_DIR.glob("daily_*.md")):
        text = f.read_text()
        lines = _extract_tune_lines(text)
        if lines:
            out[f.stem] = lines
    return out


async def aggregate_patterns() -> dict:
    """Call Claude to group tune-lines into ranked patterns. Returns the JSON dict."""
    collected = collect_all_tune_lines()
    if not collected:
        return {"patterns": [], "meta_observation": "no journals yet"}
    flat = []
    for day, lines in collected.items():
        for ln in lines:
            flat.append(f"[{day}] {ln}")
    user = (
        f"You have {len(flat)} tune suggestions from {len(collected)} daily reviews.\n\n"
        + "\n".join(flat[:200])   # cap to fit context
        + "\n\nGroup and rank as instructed."
    )
    resp = await ask_claude(SYSTEM_PROMPT, user, max_tokens=1500, use_cache=False)
    patterns = resp.get("patterns", [])
    meta = resp.get("meta_observation", "")
    # Save to journal dir
    out = {"patterns": patterns, "meta_observation": meta, "source_days": list(collected.keys())}
    (JOURNAL_DIR / "patterns_latest.json").write_text(json.dumps(out, indent=2))
    return out


def load_latest_patterns() -> dict | None:
    p = JOURNAL_DIR / "patterns_latest.json"
    if not p.exists():
        return None
    return json.loads(p.read_text())

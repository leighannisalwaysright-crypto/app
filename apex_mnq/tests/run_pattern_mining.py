"""
Multi-Campaign Pattern Mining Run
─────────────────────────────────
Runs 3 paper-trade campaigns across distinct market regimes, then aggregates
the daily Claude journals into a ranked list of pattern-based improvements.

Output: /app/apex_mnq/journal/campaigns/*.md plus patterns_latest.json
"""
from __future__ import annotations
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from apex_mnq.live import CampaignRunner
from apex_mnq.llm import pattern_aggregator


CAMPAIGNS = [
    # Distinct market regimes for diversity:
    ("2024-02-01", "2024-02-20", "Q1 2024 — choppy / sideways"),
    ("2024-07-15", "2024-08-02", "Mid 2024 — pre-Fed cut volatility"),
    ("2025-04-01", "2025-04-22", "Q2 2025 — post-rotation"),
]


async def main():
    print(f"\n══ MULTI-CAMPAIGN PATTERN MINING ══")
    print(f"Running {len(CAMPAIGNS)} campaigns sequentially…\n")
    results = []
    for i, (start, end, label) in enumerate(CAMPAIGNS, 1):
        print(f"[{i}/{len(CAMPAIGNS)}] {label}  ({start} → {end})")
        runner = CampaignRunner(start=start, end=end, min_confidence=0.7)
        await runner.run()
        prog = runner.progress()
        results.append((label, prog))
        print(f"  ✓ done · {prog['days_completed']} days · cum=${prog['cum_pnl']:.2f} · outcome={prog['apex_outcome']}")
        print()

    print("\n══ AGGREGATING PATTERNS FROM JOURNALS ══")
    patterns = await pattern_aggregator.aggregate_patterns()
    print(f"Found {len(patterns.get('patterns', []))} ranked patterns across {len(patterns.get('source_days', []))} day-files.\n")
    print(f"Meta: {patterns.get('meta_observation', '')}\n")
    for i, p in enumerate(patterns.get("patterns", []), 1):
        print(f"#{i}  {p.get('title')}  [{p.get('impact','?')}]  freq={p.get('frequency')}")
        print(f"    impl: {p.get('implementation', '')[:200]}")
        print()

    print("\n══ SUMMARY ══")
    for label, prog in results:
        print(f"  {label}: {prog['days_completed']} days, ${prog['cum_pnl']:.2f}, {prog['apex_outcome'].upper()}")


if __name__ == "__main__":
    asyncio.run(main())

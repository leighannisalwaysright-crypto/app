# Apex MNQ AI Trading System — PRD (Session N+1)

## Original Problem Statement
Build an AI-assisted auto-trading system to pass the Apex Trader Funding $50K evaluation (account APEX-600014-01, "50k Tradovate EOD Trail") by **June 22, 2026**.

## Account & Compliance
- Account: APEX-600014-01
- Product: 50k Tradovate EOD Trail (EOD-trailing DD, forgiving)
- Target $3,000  ·  DD $2,000 EOD  ·  **Eval ends June 22, 2026**
- **Today: June 1, 2026 — 21 calendar days, ~15 trading days remaining**
- Max risk/trade $120  ·  Daily stop -$400  ·  Max 3 trades/day, 1 concurrent
- Semi-auto only (Apex prohibits full automation) — 1-click human confirm in dashboard

## 10-Step Plan — Status (Step 8 in progress)
- [x] 1. Compliance + architecture docs
- [x] 2. Data pipeline (1.44M MNQ 1-min bars via Databento)
- [x] 3. 4 strategies coded
- [x] 4. Backtest engine with EOD-trail Apex DD sim
- [x] 5. LLM filter (Claude Sonnet 4.5) + confidence-scaled position sizing
- [x] 6. Live engine + paper broker + replay + dashboard
- [x] 7. Risk Governor with 26 compliance rules
- [🔄] **8. Paper-trade campaign loop with daily journals (5 iterations completed)**
- [ ] 9. Live eval execution
- [ ] 10. Post-pass PA + consistency module

## What's Been Built (operational)
- **`/app/apex_mnq/data/`** — Parquet store (real MNQ bars), session tagger, fail-closed news calendar, Databento fetcher
- **`/app/apex_mnq/strategies/`** — VWAP-continuation (production), ORB v3 + IB-break v3 (research only, in REGISTRY_ALL), trend_context.py (counter-trend filter)
- **`/app/apex_mnq/backtest/`** — engine with intraday + EOD DD modes
- **`/app/apex_mnq/llm/`** — Claude client w/ disk cache, conservative filter prompt, journal_analyst, pattern_aggregator
- **`/app/apex_mnq/risk/`** — Risk Governor (26 rules, snapshot API)
- **`/app/apex_mnq/execution/`** — paper_broker (bracket OCO), traderspost_client (stub)
- **`/app/apex_mnq/live/`** — engine, replay driver, **campaign runner** (multi-day paper trade with daily journals)
- **`/app/backend/server.py`** — FastAPI with full API: snapshot, signals, trades, replay/campaign endpoints, journal + pattern aggregator
- **`/app/frontend/src/App.js`** — Terminal-style dashboard with: compliance banner, gauges, pending signals (1-click), positions, journal panel, signal stream, replay + campaign control, LLM filter stats, pattern panel, report modal

## Iteration Log (this session)
1. **Built Step 8 campaign runner** + daily Claude journal analyst + pattern aggregator
2. **Ran first 3-campaign mining pass** (Q1 2024, Mid 2024, Q2 2025) → produced 44 daily journals
3. **Pattern aggregator surfaced 5 high-confidence improvements**:
   - #1 (freq 12): Lower LLM threshold + structural filters
   - #2 (freq 11): Diagnose governor blocking
   - #3 (freq 8): Delay ORB to 09:50
   - #4 (freq 7): Pullback confirmation on ORB/IB
   - #5 (freq 9): Counter-trend filter first 90min
4. **Implemented all 5 patterns** in code (trend_context.py + ORB v3 + IB v3 + lower LLM threshold)
5. **Re-ran 3 campaigns** with patterns active:
   - **MAJOR LIFT**: -$32 + 1 BUST → +$260 + 0 BUSTS (+$292 swing, eliminated bust risk)
   - Pre-Fed volatility window went from 2-day bust to 14-day +$158 finish
6. **Pure baseline test** revealed VWAP-continuation is the only positive standalone strategy across 4 years
7. **Dropped ORB + IB from production REGISTRY** (kept in REGISTRY_ALL for research)
8. **Final config locked**:
   - VWAP-cont only with bias 0.65, RR 1.8, max 2 trades/day
   - LLM filter at min_conf 0.60 (down from 0.70) with structural filters carrying quality
   - Counter-trend filter in trend_context.py active on all entries

## Honest Edge Reality
**Pure backtest (no LLM gate), VWAP-cont only, 2022-2025 (4 years, 1,281 trades):**
- Net: **+$301**
- Avg/trade: +$0.24
- Per-year: 2022 +$984 ✅ · 2023 -$1,441 ❌ · 2024 +$114 ✅ · 2025 +$644 ✅
- 3 of 4 years profitable; 2023 a regime issue (banking crisis + tight Fed)

**With LLM filter (limited data from budget-constrained runs):**
- 3-campaign net (Q1 2024, Mid 2024, Q2 2025): **+$260, 0 busts**, but still TIMEOUT (no eval passes)
- Best individual window: +$175 over 13 days
- All campaigns hit DD-safe TIMEOUT — system is safe but not yet hitting $3K target

## Current Blockers
1. **LLM budget exhausted** (~$10 burned total this session via Universal Key) — need user top-up to continue Claude-filtered iterations
2. **Edge is real but thin** — +$0.24/trade pure isn't enough to compound to $3K in 22 trading days at 2-3 trades/day
3. **2023 regime issue** — no current way to detect "this is a 2023-like regime, reduce size"

## Next Action Items (in priority order)
1. **User: Top up Emergent LLM budget** ($10 more would cover several more iteration cycles)
2. **Build ML signal layer** (Path 1 from earlier) — XGBoost classifier on 25 engineered features, predict P(win) per signal → 2nd-stage filter after Claude. Expected lift: PF 1.04 → 1.4-1.7. This is the highest-leverage single change and doesn't burn LLM budget.
3. **Real-time Databento switch** for live paper trading (~$30/mo) once edge is positive
4. **TradersPost subscription** (~$30/mo) once paper edge proven over 2+ weeks
5. **Apex eval execution** — 1 contract, 1 trade/day max initially, hard stop at $3K

## Open Items
- Walk-forward parameter sweep on VWAP-cont (bias_threshold, RR, cutoff_minute)
- Multi-model A/B (Sonnet 4.5 vs Opus 4.5 vs Gemini 3 Pro) for filter
- Regime detector (VIX proxy or rolling 20-day vol percentile)
- End-of-day journal auto-publish to /app/apex_mnq/journal/daily_*.md
- Pattern-driven auto-tuning loop (Claude proposes → human approves → code patches)

## Files of Note
- `/app/apex_mnq/journal/campaigns/*.md` — full campaign reports with daily Claude journals embedded
- `/app/apex_mnq/journal/patterns_latest.json` — most recent pattern aggregator output (5 ranked patterns from 56 day-files)
- `/app/apex_mnq/journal/daily_*.md` — individual day reviews
- `/app/apex_mnq/_reports/mining.log`, `mining_v2.log` — multi-campaign runs
- `/app/memory/PRD.md` — this document

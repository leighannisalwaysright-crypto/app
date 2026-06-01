# Apex MNQ AI Trading System — PRD

## Original Problem Statement
Build an AI-assisted auto-trading system to pass the Apex Trader Funding evaluation by June 20, 2026. Single instrument: MNQ (Micro Nasdaq). Platform: Tradovate. Strategy: LLM-assisted decision engine. Trader is starting from zero (no prior strategy). Has Databento data + Tradovate paid subscription.

## Architecture (locked)
- Python 3.11 + FastAPI + React
- Data: Databento MNQ.c.0 continuous front-month (1.44M 1-min bars 2022-01-03 → 2026-01-30)
- LLM: Claude Sonnet 4.5 via Emergent Universal Key (emergentintegrations)
- Backtest: Custom vectorized engine with Apex trailing-DD simulation
- Execution (planned): Tradovate REST + WebSocket, semi-auto with 1-click confirm

## Compliance Contract Locked (`/app/apex_mnq/docs/01_COMPLIANCE_CONTRACT.md`)
- $50K Eval (assumed — needs confirmation from user)
- $3,000 profit target, $2,000 trailing DD
- Max $120 risk per trade
- Daily stop -$400
- HARD STOP on profit target hit
- ±2 min red-folder news blackout, FOMC 13:55-15:00 ET blackout
- News calendar fail-closed
- Semi-auto only (Apex prohibits full automation)
- Max 3 trades/day, max 1 concurrent position
- Force flat 15:55 ET

## 10-Step Master Plan Progress
- [x] Step 1: Compliance + architecture docs
- [x] Step 2: Data pipeline (real MNQ from Databento)
- [x] Step 3: 4 strategies coded (ORB, VWAP-cont, VWAP-fade, IB-break)
- [x] Step 4: Backtest engine with Apex DD simulation
- [x] Step 5: LLM regime/filter (Claude Sonnet 4.5)
- [ ] Step 6: Tradovate execution layer + UI
- [ ] Step 7: Risk governor module
- [ ] Step 8: Paper-trade 2 weeks in Tradovate sim
- [ ] Step 9: Eval go-live
- [ ] Step 10: Post-pass PA + consistency module

## Implementation Status (Jan 2026)

### Built and Tested
- ✅ `/app/apex_mnq/data/` — schema, session_tagger (DST-aware), news_calendar (FF scraper, fail-closed), mnq_loader (Parquet), synthetic_data, fetch_databento. All tests pass.
- ✅ `/app/apex_mnq/strategies/` — base.py (Signal, Strategy proto), indicators.py (streaming VWAP/ATR/RSI/RollingVolMean), orb.py, vwap_continuation.py, vwap_fade.py (deprecated), ib_break.py. Tests pass.
- ✅ `/app/apex_mnq/backtest/` — engine.py (per-bar sim, Apex trailing DD, $0.74 RT commission, 1-tick stop slippage, force-flat 15:55), runner.py (per-strategy + composite + 12-window Apex sim).
- ✅ `/app/apex_mnq/llm/` — client.py (Claude Sonnet 4.5 via emergentintegrations, SHA1 disk cache), context_builder.py (200-word signal prompt with intraday + day-of-week context), trade_filter.py, composite_filter.py (LLMTradeFilterV2 with confidence-scaled sizing).

### Backtest Findings
**Phase 0 (unfiltered, 2024):**
- vwap_continuation: PF 1.04, win% 38.5%, +$897 net
- ORB v1: never fired (volume filter too strict, OR range filter too narrow)
- IB break v1: only 1 trade, broken retest logic
- vwap_fade: net loser (PF 0.89)

**Phase A (mechanical fixes, ORB/IB rewrites):**
- All 4 strategies firing
- Combined: PF 0.95, -$1,498, 1 DD bust → mechanical fixes alone made things worse

**Phase B (single strategy + LLM filter, Sep 2024):**
- vwap_continuation + Claude filter: PF 2.18, win% 50%, +$142 net
- 27× expectancy improvement vs unfiltered ($35 vs $1.31/trade)
- BUT only 4 trades in 30 days — too few to compound to $3K

**Phase B+ (composite + LLM v2 + confidence-scaled sizing, 10 windows):**
- 10 months, 65 trades, net -$4.84 (essentially break-even)
- 0 Apex passes, 0 DD busts
- Best months: Aug 2024 (+$81), Sep 2024 (+$67), Jun 2025 (+$42)
- LLM rarely gives 0.80+ confidence → sizing lever rarely triggers
- ORB + IB-break dilute edge

### Key Files
- `/app/apex_mnq/README.md` — project overview
- `/app/apex_mnq/docs/01_COMPLIANCE_CONTRACT.md` — hardcoded Apex rules
- `/app/apex_mnq/docs/02_SYSTEM_ARCHITECTURE.md` — module design + data flow
- `/app/apex_mnq/data/store/mnq_1m.parquet` — 1.44M real MNQ 1-min bars
- `/app/apex_mnq/llm/.cache/` — Claude response cache (SHA1 by prompt)
- `/app/backend/.env` — DATABENTO_API_KEY, EMERGENT_LLM_KEY

### Tests
- `/app/apex_mnq/tests/test_data_pipeline.py` — 6 tests ✅
- `/app/apex_mnq/tests/test_strategies.py` — 4 tests ✅
- `/app/apex_mnq/tests/test_llm_filter.py` — smoke test ✅
- `/app/apex_mnq/tests/test_filtered_backtest.py` — single-window sim ✅
- `/app/apex_mnq/tests/test_multi_window.py` — broad backtest ✅
- `/app/apex_mnq/tests/test_composite_filter.py` — composite+LLM v2 sim ✅

## Open Strategic Questions
1. Which Apex account size was purchased? (Critical — currently assumed $50K)
2. Has the eval clock started (first trade placed)?
3. Path forward:
   - Path 1: Deep ML research (4-6 weeks) — better edge
   - Path 2: Switch eval size if $50K profit/DD ratio too tight
   - Path 3: Paper-trade now (Steps 6-8) + parallel research
   - Path 4: Alternate prop firm with looser DD rules

## Next Action Items (after user decision)
- If Path 3 picked: Build Tradovate REST/WS client (Step 6) + 1-click UI + risk governor (Step 7)
- If Path 1 picked: Build ML signal layer (XGBoost on engineered features), expand LLM prompt with day-by-day labeled examples
- If Path 2 picked: Re-run backtests against the actual eval size's profit target / DD ratio
- If Path 4 picked: Research Take Profit Trader / MyFundedFutures eval rules, port compliance contract

## Backlog / Future
- Walk-forward optimization framework (train/test split + parameter sweep)
- LLM model A/B test (Claude Sonnet 4.5 vs Gemini 3 Pro vs Opus 4.5)
- End-of-day journal LLM analyst (read trades, suggest rule tweaks)
- Tradovate execution layer + 1-click confirm UI
- Post-pass PA consistency rule enforcement (50% rule)

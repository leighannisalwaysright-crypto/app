# Apex MNQ AI Trading System — PRD

## Original Problem Statement
Build an AI-assisted auto-trading system to pass the Apex Trader Funding $50K evaluation (account APEX-600014-01, "50k Tradovate EOD Trail") by June 22, 2026. Single instrument: MNQ. Platform: Tradovate. AI: LLM-assisted decision engine (Claude Sonnet 4.5). Trader starts from zero. Has Databento + Tradovate.

## Architecture (locked)
- Python 3.11 + FastAPI + React 19 + Tailwind + lucide-react + recharts
- Data: Databento MNQ.c.0 continuous front-month (1.44M 1-min bars, Jan 2022 → Jan 2026)
- LLM: Claude Sonnet 4.5 via Emergent Universal Key (emergentintegrations)
- Backtest engine: Custom vectorized with Apex EOD-trail DD simulation
- Live engine: Replay mode (paper-trading) → Live (Databento real-time, future)
- Execution: PaperBroker (now) → TradersPost webhook (when live; stub built)
- Compliance: HARD-CODED Risk Governor enforcing all 26 rules from compliance contract

## Account & Compliance (verified from member dashboard screenshot)
- Account: APEX-600014-01
- Product: **50k Tradovate EOD Trail** (EOD-trailing DD, not intraday — much more forgiving)
- Profit target: $3,000  ·  Trailing DD: $2,000 (EOD only)
- Eval expires: **2026-06-22** (~5 months runway from Jan 2026)
- Max risk per trade: $120  ·  Daily stop: -$400  ·  Max 3 trades/day, 1 concurrent
- HARD STOP on $3K target  ·  News blackouts ±2min red folder + FOMC 13:55-15:00 ET
- Semi-auto only: 1-click human confirmation required (Apex prohibits full automation)

## 10-Step Master Plan Progress
- [x] Step 1: Compliance + architecture docs
- [x] Step 2: Data pipeline (real MNQ from Databento)
- [x] Step 3: 4 strategies coded (ORB, VWAP-cont, VWAP-fade [dropped], IB-break)
- [x] Step 4: Backtest engine with Apex DD simulation (both intraday + EOD modes)
- [x] Step 5: LLM filter (Claude Sonnet 4.5) + confidence-scaled position sizing
- [x] Step 6: Live engine + paper broker + replay mode + 1-click confirm UI ✅
- [x] Step 7: Risk Governor module (26-rule compliance enforcer) ✅
- [ ] Step 8: 2-week paper-trade campaign (in progress — replay mode running)
- [ ] Step 9: Live eval execution
- [ ] Step 10: Post-pass PA + consistency module

## Latest Backtest Findings (10-window, 2024-2025)
Composite (VWAP-cont + ORB + IB-break) + Claude LLM filter (min_conf 0.7) + confidence-scaled sizing:
- 65 trades across 10 months
- Net: -$4.84 (essentially break-even)
- 0 PASS, 0 BUST
- Best months: Aug 2024 (+$81, PF 1.93), Sep 2024 (+$67, PF 1.71), Jun 2025 (+$42, PF 2.04)
- Best window in earlier vwap-only test: Sep 2024 PF 2.18
- **Conclusion**: Infrastructure solid, risk controls perfect, but edge currently insufficient for reliable $3K target

## Implementation Status (Jan 2026)

### Built and Operational
- ✅ `/app/apex_mnq/data/` — schema, session_tagger, news_calendar (FF scraper, fail-closed), mnq_loader (Parquet), synthetic_data, fetch_databento. 6 tests passing.
- ✅ `/app/apex_mnq/strategies/` — base, indicators (streaming VWAP/ATR/RSI), orb, vwap_continuation, ib_break (vwap_fade deprecated). 4 tests passing.
- ✅ `/app/apex_mnq/backtest/` — engine.py (with intraday + EOD trail modes), runner.py.
- ✅ `/app/apex_mnq/llm/` — client (Claude 4.5 via Emergent + SHA1 disk cache), context_builder, trade_filter, composite_filter (confidence-scaled sizing).
- ✅ `/app/apex_mnq/risk/` — governor.py (26-rule compliance enforcer with snapshot API).
- ✅ `/app/apex_mnq/execution/` — paper_broker (bracket OCO sim), traderspost_client (webhook stub, disabled until subscription).
- ✅ `/app/apex_mnq/live/` — engine (orchestrates strategy+LLM+governor+broker), replay (historical-bar driver at configurable speed).
- ✅ `/app/backend/server.py` — FastAPI with: /api/snapshot, /api/signals, /api/trades, /api/violations, /api/compliance, /api/replay/start, /api/replay/stop, /api/signal/{id}/confirm, /api/signal/{id}/reject, /api/panic
- ✅ `/app/frontend/src/App.js` — terminal-style dashboard: compliance banner, P&L/DD gauges, pending signals (1-click confirm), open positions (panic flatten), trade journal, signal stream, replay control, LLM filter stats. All elements have data-testid.

### Key Files
- `/app/apex_mnq/README.md`
- `/app/apex_mnq/docs/01_COMPLIANCE_CONTRACT.md` (updated to EOD trail)
- `/app/apex_mnq/docs/02_SYSTEM_ARCHITECTURE.md`
- `/app/apex_mnq/data/store/mnq_1m.parquet` — 1.44M real MNQ 1-min bars
- `/app/apex_mnq/llm/.cache/` — Claude response cache
- `/app/backend/.env` — DATABENTO_API_KEY, EMERGENT_LLM_KEY

### Tests
- 6 data-pipeline tests passing
- 4 strategy tests passing
- LLM filter smoke test passing
- 10-window backtest passing
- Live engine running via supervisor backend

## Decisions Locked
- Single base strategy + composite gating: ORB + VWAP-cont + IB-break
- LLM filter: Claude Sonnet 4.5, min_confidence 0.7, conservative-by-default
- Position sizing: 1c at conf 0.70-0.79, 2c at 0.80+, 2c + 2.5R target at 0.90+
- Apex EOD trail (verified) — much more forgiving than original intraday assumption
- TradersPost = chosen execution bridge (when going live, ~$30/mo)
- Paper-trading first (free), TradersPost subscription deferred until edge proven

## Next Action Items
1. Run replay-mode paper trading on multiple historical windows; observe LLM decisions in dashboard
2. Iterate strategy edge:
   - Tune LLM prompt to give higher confidence (0.85+) on clear setups — current calibration too tight
   - Or research ML signal layer (XGBoost on engineered features)
3. Switch to real-time Databento data feed for "live paper" mode (~$30-50/mo)
4. When edge proven over 2+ weeks paper: subscribe to TradersPost, point execution to Apex account
5. Go-live on real eval with 1 contract initially, scale to 2 after 5 winning days
6. Lock the day when $3K hit; do not "trade for fun" after

## Backlog
- Walk-forward parameter optimization (train 2022-2024 / test 2025)
- LLM model A/B test (Claude 4.5 vs Gemini 3 Pro vs Opus 4.5)
- End-of-day journal LLM analyst — read trades, suggest rule tweaks
- ML signal layer (gradient-boosted classifier on order-flow proxies)
- Post-pass PA consistency rule enforcement (50% rule auto-warning at 40%)
- Real-time Databento WebSocket integration
- Mobile-friendly UI variant

## Known Limitations
- Current edge is break-even on real MNQ 2024-2025 — needs further iteration
- LLM cost: ~$3-5 per full multi-window backtest (caching helps)
- Replay mode speed bounded by LLM latency (~3s per signal eval)
- TradersPost execution path not yet activated (deferred until paper-trade proves edge)

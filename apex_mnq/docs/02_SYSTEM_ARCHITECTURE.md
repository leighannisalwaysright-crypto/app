# SYSTEM ARCHITECTURE — Apex MNQ LLM-Assisted Trading System
**Version:** 1.0  |  **Stack:** Python 3.11 · FastAPI · React · Tradovate API · Claude Sonnet 4.5

---

## 1. HIGH-LEVEL DATA FLOW

```
┌─────────────────────────────────────────────────────────────────────┐
│                          MORNING (08:00–09:30 ET)                    │
│                                                                       │
│   News Calendar  ┐                                                    │
│   Overnight Data ├──►  LLM Regime Classifier (Claude 4.5)             │
│   Pre-mkt Levels ┘         │                                          │
│                            ▼                                          │
│                  daily_plan.json   (regime + enabled setups + bias)   │
└─────────────────────────────┬───────────────────────────────────────┘
                              │
┌─────────────────────────────▼───────────────────────────────────────┐
│                       LIVE SESSION (09:30–15:55 ET)                  │
│                                                                       │
│  Tradovate WS  ──►  Market Data Bus  ──►  Strategy Engine (4 setups) │
│                                                  │                    │
│                                                  ▼                    │
│                                          Signal Candidate             │
│                                                  │                    │
│                                                  ▼                    │
│                                       ┌──────────────────┐            │
│                                       │  Risk Governor   │  ◄── Rules │
│                                       │  (compliance)    │            │
│                                       └────────┬─────────┘            │
│                                                │ PASS                 │
│                                                ▼                      │
│                                       ┌──────────────────┐            │
│                                       │  UI Confirm Panel │ ◄── HUMAN │
│                                       │  (30s window)     │   1-CLICK │
│                                       └────────┬─────────┘            │
│                                                │ CONFIRMED            │
│                                                ▼                      │
│                                  Tradovate REST: Bracket OCO Order    │
│                                                │                      │
│                                                ▼                      │
│                                      Position Monitor + Journal       │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 2. COMPONENT BREAKDOWN

### 2.1 Data Layer (`/app/apex_mnq/data/`)
- **`mnq_loader.py`** — Loads historical MNQ 1-min data (Parquet)
- **`live_feed.py`** — Tradovate WebSocket → in-memory bar aggregator (1m, 5m, 15m)
- **`news_calendar.py`** — ForexFactory scraper, caches daily; flags red-folder ±2 min windows
- **`session_tagger.py`** — Tags each bar with session (premkt, open-30, midday, power-hour, close)

### 2.2 Strategy Engine (`/app/apex_mnq/strategies/`)
Each strategy is a class implementing:
```python
class Strategy:
    name: str
    def on_bar(self, bar, context) -> Optional[Signal]: ...
    def manage_trade(self, position, bar) -> Optional[Action]: ...
```
- **`orb.py`** — Opening Range Breakout (5-min and 15-min)
- **`vwap_continuation.py`** — Trend-day VWAP pullback long/short
- **`vwap_fade.py`** — 2σ extension fade back to VWAP
- **`ib_break.py`** — Initial Balance (first hour) break + retest

### 2.3 LLM Decision Layer (`/app/apex_mnq/llm/`)
- **`regime_classifier.py`** — Claude Sonnet 4.5, runs at 09:00 ET daily
  - Input: overnight range, ES/NQ futures gap, VIX, ATR, calendar
  - Output: `{regime: "trend_up|trend_down|balance|news_risk", enabled_setups: [...], bias: -1|0|+1, notes: "..."}`
- **`trade_filter.py`** — Mid-session reasoning: when a setup fires, LLM gets context and returns GO/NO-GO with confidence (>0.6 to allow)
- **`journal_analyst.py`** — End-of-day: reads journal, summarizes mistakes, suggests rule tweaks (read-only, never auto-updates rules)

### 2.4 Risk Governor (`/app/apex_mnq/risk/governor.py`)
Single class. Every signal flows through `governor.evaluate(signal) -> Verdict`. Implements all R-* rules from compliance contract. Maintains live state:
- `daily_pnl`, `equity_peak`, `trailing_dd_remaining`, `trades_today`, `consecutive_losses`, `is_kill_switch_active`

### 2.5 Execution Layer (`/app/apex_mnq/execution/`)
- **`tradovate_client.py`** — REST + WS wrapper; auth, account, orders, positions
- **`bracket_manager.py`** — Builds OCO bracket: entry + stop + target
- **`position_monitor.py`** — Polls open positions every 1s; triggers force-flat at 15:55
- **`paper_broker.py`** — Sim broker for backtest/paper trading (same interface as Tradovate)

### 2.6 UI (`/app/apex_mnq/ui/`)
Minimal React dashboard (served via FastAPI):
- **Today's plan** (regime, enabled setups, bias)
- **Live equity curve + DD distance gauge**
- **Signal queue**: incoming signal → countdown timer (30s) → [CONFIRM] [REJECT] buttons
- **Position card**: live P&L, stop/target, [PANIC FLATTEN] button
- **Daily journal feed**

### 2.7 Journal (`/app/apex_mnq/journal/`)
- **`trades.jsonl`** — Every trade: entry, exit, P&L, setup, regime, LLM notes, slippage
- **`signals.jsonl`** — Every signal generated (including rejected ones)
- **`violations.log`** — Any governor block reason
- **`daily_summary.md`** — LLM-generated end-of-day review

---

## 3. TECH STACK

| Layer | Tech |
|---|---|
| Backend | Python 3.11, FastAPI, asyncio, websockets, httpx |
| LLM | `emergentintegrations` → Claude Sonnet 4.5 (via Emergent Universal Key) |
| Data | Pandas, NumPy, Parquet (pyarrow), DuckDB for backtest queries |
| Backtest | Custom vectorized engine (no vectorbt — too rigid for trailing DD sim) |
| Execution | Tradovate REST + WebSocket (Python client built in-house) |
| Frontend | React + Tailwind + lucide-react + shadcn/ui |
| Storage | MongoDB (trade journal, daily plans, configs) |
| Scheduling | APScheduler (daily LLM run at 09:00 ET, force-flat at 15:55 ET) |

---

## 4. SECURITY & CREDENTIALS

All secrets in `/app/backend/.env`:
- `TRADOVATE_USERNAME`, `TRADOVATE_PASSWORD`, `TRADOVATE_APP_ID`, `TRADOVATE_APP_VERSION`, `TRADOVATE_CID`, `TRADOVATE_SECRET`, `TRADOVATE_DEVICE_ID`
- `EMERGENT_LLM_KEY`
- `FOREXFACTORY_USER_AGENT` (for polite scraping)

Tradovate has a **demo** and **live** environment — system flags clearly in UI which is active.

---

## 5. DEPLOYMENT MODES

| Mode | Purpose | Broker | Risk Active |
|---|---|---|---|
| `BACKTEST` | Historical replay | `paper_broker` | Simulated |
| `PAPER` | Live data, sim orders | Tradovate Demo | Full (real DD calc) |
| `EVAL` | Real Apex eval account | Tradovate Live | Full + extra safety |
| `FUNDED` | Post-pass PA account | Tradovate Live | Full + consistency rule |

Mode is set via `TRADING_MODE` env var. **Default = `BACKTEST`** — must be explicitly set to go live.

---

## 6. BUILD ORDER (maps to 10-step plan)

| Step | Deliverable | Module(s) |
|---|---|---|
| 1 | Compliance + arch docs | `docs/` |
| 2 | Data pipeline | `data/` |
| 3 | 4 strategies coded | `strategies/` |
| 4 | Backtest engine + reports | `backtest/` |
| 5 | LLM regime + filter | `llm/` |
| 6 | Tradovate client + UI | `execution/`, `ui/` |
| 7 | Risk governor + kill switch | `risk/` |
| 8 | Paper-trade 2 weeks | full stack |
| 9 | Eval go-live | full stack |
| 10 | PA + consistency module | `risk/consistency.py` |

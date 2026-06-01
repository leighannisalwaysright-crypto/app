# APEX TRADER FUNDING — COMPLIANCE CONTRACT
**Version:** 1.0  |  **Account:** $50K Evaluation (Trailing DD)  |  **Instrument:** MNQ only  |  **Session:** RTH only

This document is the supreme law of the system. Any code, signal, or decision that violates a rule here is automatically blocked by the **Risk Governor** (see `risk/governor.py`).

---

## 1. ACCOUNT PARAMETERS (HARDCODED CONSTANTS)

| Key | Value | Source / Notes |
|---|---|---|
| `ACCOUNT_SIZE` | 50_000 | $50K Apex Eval "50k Tradovate EOD Trail" |
| `ACCOUNT_NUMBER` | APEX-600014-01 | Confirmed from member dashboard |
| `EVAL_PRODUCT` | 50k Tradovate EOD Trail | EOD-trailing DD (NOT intraday) |
| `PROFIT_TARGET` | 3_000 | Closing balance ≥ 53,000 |
| `TRAILING_DD` | 2_000 | **END-OF-DAY trailing DD** — only checks at session close |
| `TRAILING_DD_MODE` | "eod" | EOD-only (intraday spikes don't matter for DD) |
| `MAX_CONTRACTS_ALLOWED` | 10 (MNQ micros) | Per Apex tier table |
| `MAX_CONTRACTS_USED` | **2** | Self-imposed: start with 1, escalate to 2 only after 5 winning days |
| `MIN_TRADING_DAYS` | 1 | Eval has no minimum, but we plan for 7+ days |
| `EVAL_EXPIRES` | 2026-06-22 | From dashboard screenshot |

---

## 2. HARD RULES (system blocks if violated)

### 2.1 Session Rules
- **R-S1**: Trade only **09:30:00 – 15:55:00 ET** (RTH). No overnight, no Globex.
- **R-S2**: **Flat by 15:55 ET**. Risk governor force-closes any open position at 15:55:00.
- **R-S3**: No trades in the **first 60 seconds** of RTH (09:30:00–09:31:00) — too volatile, slippage risk.

### 2.2 News Rules (Apex explicitly prohibits news exploitation)
- **R-N1**: NO new entries within **±2 minutes** of any **red-folder** US economic release (CPI, NFP, FOMC, PPI, ISM, Retail Sales, GDP, Unemployment Claims, JOLTS).
- **R-N2**: Block trading entirely on **FOMC announcement day from 13:55 ET until 15:00 ET**.
- **R-N3**: Source: ForexFactory.com calendar (cached daily); fail-closed if calendar unreachable.

### 2.3 Risk Rules
- **R-R1**: **Daily stop-loss**: stop trading for the day if realized P&L ≤ **-$400** (= 1/5 of total DD buffer).
- **R-R2**: **Trailing DD safety margin**: block new entries if `(equity_peak - current_equity) ≥ $1,400` (=$600 buffer to true DD limit).
- **R-R3**: **Max 3 trades per day**.
- **R-R4**: **Max 1 open position at a time** (no pyramiding, no hedging — Apex prohibits hedging).
- **R-R5**: Every trade MUST have a **hard stop loss** attached at order entry (bracket OCO). No naked positions.
- **R-R6**: Per-trade max risk: **$120** (= 1 MNQ × 60 ticks × $0.50/tick, OR 2 MNQ × 30 ticks). ~2.4% of account, ~6% of DD buffer.
- **R-R7**: Once **profit target $3,000 reached**, **HARD STOP** — system locks all trading for the remainder of the evaluation. No exceptions, no "one more trade." Eval is complete; wait for PA activation.

### 2.4 Compliance Rules (Apex policy)
- **R-C1**: **NO full automation.** Every entry signal requires **human click-to-confirm** via the UI panel within a 30-second window, else signal expires.
- **R-C2**: Exit management (stop + target) IS allowed to be automated via bracket OCO — this is standard and Apex-compliant.
- **R-C3**: **NO copy trading, NO account sharing, NO VPN/IP hopping.** One trader, one device, one IP region.
- **R-C4**: **NO HFT patterns** — minimum 30-second hold per trade (system enforces).
- **R-C5**: **NO grid, NO martingale, NO DCA-into-loss.** Each trade is independent.
- **R-C6**: **Stay manned**: trader must be physically at screen during any active session (logged via heartbeat).

### 2.5 Instrument Rules
- **R-I1**: MNQ only. No MES, no other futures, no stacking.
- **R-I2**: Front month only (auto-rolled per CME calendar).

---

## 3. SOFT RULES (warnings, not blocks)

- **S-1**: Prefer setups with R:R ≥ 1.5
- **S-2**: Skip Mondays before 10:00 ET and Fridays after 14:00 ET (low edge windows in MNQ research)
- **S-3**: If 2 consecutive losses → mandatory 30-min cool-down
- **S-4**: If equity > peak − $100 (i.e., near new high), reduce size by 50% next trade (preserve trailing DD buffer)

---

## 4. KILL-SWITCH CONDITIONS (immediate flatten + lock account)

System halts ALL trading and locks for the day if ANY of:
- Trailing DD breach imminent (within $400 of limit)
- 3 consecutive losing trades
- Realized daily loss ≤ -$400
- API connection lost > 60 seconds while position open
- Tradovate sends margin warning
- Manual user "PANIC" button pressed

---

## 5. POST-PASS (Performance Account) ADDITIONAL RULES

Once eval is passed, these activate:
- **50% Consistency Rule**: no single profitable day > 50% of total profit-since-last-payout. System will warn at 40%.
- **Trailing DD locks at $50,100** once equity peak hits $52,100.
- **Minimum 8 winning days** before first payout request.
- **Max payout**: first 3 payouts capped (60% / 80% / 100% per Apex tier).

---

## 6. VIOLATION POLICY

Any code path that could violate Rules R-* must be:
1. Wrapped in `RiskGovernor.check()` before execution
2. Logged to `/app/apex_mnq/journal/violations.log`
3. Unit-tested in `/app/apex_mnq/tests/test_governor.py`

**A failing governor test = no live trading. Period.**

# Apex MNQ LLM-Assisted Trading System

**Goal:** Pass Apex Trader Funding $50K evaluation on MNQ (Micro E-mini Nasdaq) by **June 20, 2026**, using a semi-automated, LLM-assisted, Apex-compliant trading system on Tradovate.

## Status
- [x] Step 1: Compliance contract + architecture locked
- [ ] Step 2: Data pipeline
- [ ] Step 3: Strategy library (ORB, VWAP-cont, VWAP-fade, IB-break)
- [ ] Step 4: Vectorized backtest + walk-forward
- [ ] Step 5: LLM regime classifier + trade filter
- [ ] Step 6: Tradovate execution + UI
- [ ] Step 7: Risk governor + kill switch (compliance enforcer)
- [ ] Step 8: 2-week paper-trade in Tradovate sim
- [ ] Step 9: Eval go-live (small size)
- [ ] Step 10: Post-pass / PA consistency module

## Key Docs
- [`docs/01_COMPLIANCE_CONTRACT.md`](docs/01_COMPLIANCE_CONTRACT.md) — Hard rules system MUST obey
- [`docs/02_SYSTEM_ARCHITECTURE.md`](docs/02_SYSTEM_ARCHITECTURE.md) — Component & data-flow design

## Compliance Model
**Semi-automated, human-in-the-loop.** Every entry requires 1-click confirmation in the UI within 30 seconds. Exit (bracket OCO) and risk management are automated. This is the Apex-compliant pattern per their 2026 prohibited-activities rules.

## Deadline
June 20, 2026 — ~5 months runway. Plan reserves ~4 months for build/test, ~1 month buffer for eval execution.

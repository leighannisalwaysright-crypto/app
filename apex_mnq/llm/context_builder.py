"""
Context builder — turns a (signal, bars_so_far) pair into a compact LLM prompt.

The LLM needs enough context to filter signals without being expensive. We
include:
  * Signal: side, entry, stop, target, R:R, strategy, rationale
  * Day setup: prior-day close, today's open, gap (pts & %), pre-mkt range
  * Intraday: time of day, current VWAP, VWAP distance, session high/low,
              ATR(14)-1m, last 10 bars summary
  * Day-of-week, FOMC-day flag
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional
import pandas as pd
import numpy as np

from apex_mnq.strategies import Signal, Side
from apex_mnq.strategies.indicators import SessionVWAP, ATR, typical_price


SYSTEM_PROMPT = """You are a senior prop-trading risk analyst evaluating MNQ \
(Micro Nasdaq) intraday signals for an Apex $50K evaluation ($3K target, $2K \
EOD trail DD, ~$120 max risk per trade). Your job is to MAXIMIZE pass-rate by \
filtering out marginal trades.

You are CONSERVATIVE BY DEFAULT. The default action is SKIP. Only TAKE when \
the setup is clearly above-average.

## Calibration rule (CRITICAL)
Confidence MUST reflect rarity:

  0.90-0.99  Reserved for ~1 in 30 signals — picture-perfect: strong trend day, \
             all confluences align, no friction.

  0.80-0.89  Reserved for ~1 in 10 signals — clearly favorable, 4+ confluences, \
             no red flags, R:R ≥ 1.5.

  0.70-0.79  Reserved for ~1 in 5 signals — above-average, some confluence but \
             some friction.

  0.50-0.69  Marginal — SKIP these. Equal pros and cons = no edge.

  Below 0.50 Clear red flag — SKIP.

When unsure between two confidence buckets, choose the LOWER one.

## RED FLAGS (auto-SKIP)
- Time is 12:00-13:00 ET (lunch chop)
- Last 5 bars contradict signal direction
- Stop > 60 ticks (too wide)
- Friday after 14:30 ET
- ATR(14) < 2 pts (dead market)
- R:R < 1.5

## GREEN FLAGS (boost confidence within rarity rules)
- 80%+ of today's closes already on the signal-bias side of VWAP
- Strong directional 10-bar move matching signal
- 09:45-11:30 ET (highest-edge window)
- Tuesday-Thursday
- No major news day

## Output (strict — no other text outside the json tags)
<json>
{
  "decision": "TAKE" or "SKIP",
  "confidence": 0.00-1.00,
  "reasoning": "one sentence, ≤25 words"
}
</json>
"""


def _et(ts) -> pd.Timestamp:
    return pd.Timestamp(ts).tz_convert("America/New_York")


def build_user_prompt(signal: Signal, day_bars: pd.DataFrame, prior_day_close: Optional[float] = None) -> str:
    """Build a compact 200-word context for the LLM."""
    et_now = _et(signal.ts_utc)
    day_bars = day_bars.reset_index(drop=True)
    if day_bars.empty:
        return "No data."

    # Compute VWAP for day so far
    tp = (day_bars["high"] + day_bars["low"] + day_bars["close"]) / 3.0
    vwap = (tp * day_bars["volume"]).sum() / max(day_bars["volume"].sum(), 1)
    today_high = day_bars["high"].max()
    today_low = day_bars["low"].min()
    today_open = day_bars["open"].iloc[0]
    current_price = signal.entry_price
    gap = (today_open - prior_day_close) if prior_day_close else 0.0

    # ATR(14) on 1-min closes
    atr = None
    if len(day_bars) >= 15:
        h = day_bars["high"].values
        l = day_bars["low"].values
        c = day_bars["close"].values
        tr = np.maximum.reduce([h[1:] - l[1:], np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])])
        atr = tr[-14:].mean()

    # Last 10 bar summary
    recent = day_bars.tail(10)
    above_vwap = (recent["close"] > vwap).sum()
    below_vwap = (recent["close"] < vwap).sum()
    rng_recent = recent["high"].max() - recent["low"].min()

    # Bias percentages over the whole day so far
    pct_above = (day_bars["close"] > vwap).mean() * 100
    pct_below = (day_bars["close"] < vwap).mean() * 100

    dow = et_now.day_name()
    time_str = et_now.strftime("%H:%M ET")
    prior_close_str = f"{prior_day_close:.2f}" if prior_day_close else "n/a"
    atr_str = f"{atr:.2f}" if atr is not None else "n/a"

    return f"""SIGNAL TO EVALUATE
================
Side:           {signal.side.value.upper()}
Entry:          {signal.entry_price:.2f}
Stop:           {signal.stop_price:.2f}  ({signal.risk_ticks} ticks, ${signal.risk_dollars:.0f} risk on {signal.contracts}c)
Target:         {signal.target_price:.2f}  (R:R = {signal.rr:.2f}, ${signal.reward_dollars:.0f} reward)
Strategy:       {signal.strategy}
Rationale:      {signal.rationale}

DAY CONTEXT
================
Time:           {time_str} ({dow})
Today open:     {today_open:.2f}
Prior day close: {prior_close_str}
Gap:            {gap:+.2f} pts
Session VWAP:   {vwap:.2f}
Today H/L:      {today_high:.2f} / {today_low:.2f}
Current price:  {current_price:.2f}  (VWAP dist: {current_price - vwap:+.2f} pts)
ATR(14) 1m:     {atr_str} pts
Bars so far:    {len(day_bars)}
Bias today:     {pct_above:.0f}% closes above VWAP, {pct_below:.0f}% below

LAST 10 BARS
================
Range:          {rng_recent:.2f} pts
Above VWAP:     {above_vwap}/10
Below VWAP:     {below_vwap}/10
Net move:       {(recent['close'].iloc[-1] - recent['close'].iloc[0]):+.2f} pts

Decide: TAKE or SKIP this signal."""

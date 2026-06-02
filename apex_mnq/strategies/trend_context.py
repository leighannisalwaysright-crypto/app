"""
Trend context module — addresses Pattern #5 (freq 9, HIGH impact).

Provides:
  - prior_day_change(history) → +/- points
  - overnight_inventory(history) → "long" | "short" | "balanced"
  - is_counter_trend(signal, history, mod_et) → bool

Blocks counter-trend entries in the first 90 minutes of RTH when overnight
direction contradicts the signal side.
"""
from __future__ import annotations
from typing import Optional
import pandas as pd
from apex_mnq.strategies import Signal, Side


def prior_day_change(history: pd.DataFrame) -> Optional[float]:
    """Net change from prior trading day's last close to today's open. None if not enough data."""
    if history.empty:
        return None
    et = history["ts_utc"].dt.tz_convert("America/New_York")
    day = et.dt.date
    today = day.iloc[-1]
    today_bars = history[day == today]
    prior_bars = history[day < today]
    if prior_bars.empty or today_bars.empty:
        return None
    prior_close = float(prior_bars["close"].iloc[-1])
    today_open = float(today_bars["open"].iloc[0])
    return today_open - prior_close


def overnight_inventory(history: pd.DataFrame) -> str:
    """Classify overnight session direction by net movement vs range."""
    if history.empty:
        return "unknown"
    et = history["ts_utc"].dt.tz_convert("America/New_York")
    day = et.dt.date
    today = day.iloc[-1]
    # Bars from prior session close (17:00 ET prior day) to RTH open today
    prior_overnight = history[(day < today) | (
        (day == today) & (et.dt.hour < 9) | ((et.dt.hour == 9) & (et.dt.minute < 30))
    )]
    # Take the last 18h of bars
    if len(prior_overnight) < 60:
        return "unknown"
    overnight = prior_overnight.tail(360)
    rng = overnight["high"].max() - overnight["low"].min()
    if rng <= 0:
        return "balanced"
    net = overnight["close"].iloc[-1] - overnight["open"].iloc[0]
    ratio = net / rng
    if ratio > 0.35:
        return "long"
    if ratio < -0.35:
        return "short"
    return "balanced"


def is_counter_trend(signal: Signal, history, mod_et: int) -> tuple[bool, str]:
    """Pattern #5 rule: block counter-trend in first 90 min when overnight contradicts.

    Returns (is_counter_trend, reason). Safe with history=None.
    """
    if mod_et < 9 * 60 + 30 or mod_et >= 11 * 60:
        return False, ""
    if history is None or len(history) == 0:
        return False, ""

    pdc = prior_day_change(history)
    oni = overnight_inventory(history)

    if signal.side == Side.SHORT:
        if pdc is not None and pdc > 8.0 and oni == "long":
            return True, f"counter-trend SHORT: prior_day=+{pdc:.1f}, overnight=long"
    if signal.side == Side.LONG:
        if pdc is not None and pdc < -8.0 and oni == "short":
            return True, f"counter-trend LONG: prior_day={pdc:.1f}, overnight=short"
    return False, ""

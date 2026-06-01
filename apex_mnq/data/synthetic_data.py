"""
Synthetic MNQ data generator for pipeline testing.

NOT for backtesting — this exists so we can validate the loader / session
tagger / news layer / backtest engine end-to-end without blocking on a paid
data source. Real backtests will use Databento-sourced data via fetch_databento.py.

The generator produces realistic-looking MNQ 1-min bars:
  * Geometric Brownian Motion drift
  * Intraday volatility smile (high at open & close, low at midday)
  * Volume profile mirroring volatility
  * Weekend / overnight gaps respected (no bars during 'closed' sessions)
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
from .session_tagger import tag_sessions_df
from .schema import BAR_COLUMNS, MNQ_TICK_SIZE


def _vol_multiplier(et_minute_of_day: int) -> float:
    """Intraday vol smile in ET minutes. Peaks at 09:30 and 15:55."""
    open_m = 9 * 60 + 30
    close_m = 16 * 60
    if et_minute_of_day < open_m or et_minute_of_day > close_m:
        return 0.35  # quiet overnight
    # parabola: high near open & close, dip near midday (12:45)
    midday = 12 * 60 + 45
    span = max(midday - open_m, close_m - midday)
    dist = abs(et_minute_of_day - midday) / span
    return 0.5 + 1.2 * (dist ** 1.5)


def generate_synthetic_mnq(
    start: str | datetime = "2024-01-02",
    end: str | datetime = "2024-12-31",
    start_price: float = 18000.0,
    annual_vol: float = 0.20,
    annual_drift: float = 0.10,
    seed: int = 42,
) -> pd.DataFrame:
    """Generate synthetic 1-min MNQ bars between [start, end] inclusive.

    Returns a DataFrame in canonical BAR_COLUMNS order, sessions tagged,
    'closed' bars excluded.
    """
    rng = np.random.default_rng(seed)
    start_ts = pd.Timestamp(start, tz="UTC") if isinstance(start, str) else pd.Timestamp(start)
    end_ts = pd.Timestamp(end, tz="UTC") if isinstance(end, str) else pd.Timestamp(end)
    if start_ts.tzinfo is None:
        start_ts = start_ts.tz_localize("UTC")
    if end_ts.tzinfo is None:
        end_ts = end_ts.tz_localize("UTC")

    # 1-minute grid
    idx = pd.date_range(start_ts, end_ts, freq="1min", tz="UTC")
    df = pd.DataFrame({"ts_utc": idx})
    df = tag_sessions_df(df)
    df = df[df["session"] != "closed"].reset_index(drop=True)
    if df.empty:
        return df

    et = df["ts_utc"].dt.tz_convert("America/New_York")
    mod = (et.dt.hour * 60 + et.dt.minute).to_numpy()
    vol_mult = np.array([_vol_multiplier(m) for m in mod])

    # Per-minute vol/drift from annualized inputs (252 trading days, 1440 min/day approx weighted)
    minutes_per_year = 252 * 23 * 60   # CME ~23h/day
    per_min_vol = annual_vol / np.sqrt(minutes_per_year)
    per_min_drift = annual_drift / minutes_per_year

    eps = rng.standard_normal(len(df))
    log_rets = per_min_drift + per_min_vol * vol_mult * eps
    log_price = np.log(start_price) + np.cumsum(log_rets)
    close = np.exp(log_price)

    # Build OHLC with intra-bar wick proportional to vol
    bar_range = close * per_min_vol * vol_mult * 1.5
    high = close + rng.uniform(0.1, 1.0, size=len(df)) * bar_range
    low = close - rng.uniform(0.1, 1.0, size=len(df)) * bar_range
    open_ = np.empty_like(close)
    open_[0] = start_price
    open_[1:] = close[:-1]

    # Round to MNQ tick
    def _round_tick(x):
        return np.round(x / MNQ_TICK_SIZE) * MNQ_TICK_SIZE

    open_ = _round_tick(open_)
    close = _round_tick(close)
    high = _round_tick(np.maximum.reduce([high, open_, close]))
    low = _round_tick(np.minimum.reduce([low, open_, close]))

    # Volume: scaled vol multiplier, integer
    vol_base = 800
    volume = (vol_base * vol_mult * (1.0 + 0.4 * rng.standard_normal(len(df)))).clip(min=10).astype(int)

    df["open"] = open_
    df["high"] = high
    df["low"] = low
    df["close"] = close
    df["volume"] = volume
    df["symbol"] = "MNQ"
    df["news_block"] = False  # synthetic data has no news

    return df[BAR_COLUMNS]

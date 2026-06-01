"""
MNQ Bar Loader / Writer — Parquet-backed store.

Default store location: /app/apex_mnq/data/store/mnq_1m.parquet

All bars are persisted in the canonical BAR_COLUMNS order. Loads are
filterable by date range. If the store does not exist, callers should run
either fetch_databento.py (real data) or generate_synthetic_mnq() (test data).
"""
from __future__ import annotations
from pathlib import Path
from typing import Optional
import pandas as pd
from .schema import BAR_COLUMNS

DEFAULT_STORE = Path("/app/apex_mnq/data/store/mnq_1m.parquet")


def save_mnq(df: pd.DataFrame, path: Path = DEFAULT_STORE) -> Path:
    """Persist a bar DataFrame to Parquet in canonical schema."""
    missing = [c for c in BAR_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"DataFrame missing required columns: {missing}")
    path.parent.mkdir(parents=True, exist_ok=True)
    df[BAR_COLUMNS].to_parquet(path, index=False, compression="zstd")
    return path


def load_mnq(
    start: Optional[str | pd.Timestamp] = None,
    end: Optional[str | pd.Timestamp] = None,
    path: Path = DEFAULT_STORE,
    rth_only: bool = False,
) -> pd.DataFrame:
    """Load MNQ bars, optionally filtered by [start, end] (UTC) and session."""
    if not path.exists():
        raise FileNotFoundError(
            f"MNQ store not found at {path}. Generate with synthetic_data or "
            f"fetch with fetch_databento.py first."
        )
    df = pd.read_parquet(path)
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], utc=True)
    if start is not None:
        df = df[df["ts_utc"] >= pd.Timestamp(start, tz="UTC")]
    if end is not None:
        df = df[df["ts_utc"] <= pd.Timestamp(end, tz="UTC")]
    if rth_only:
        rth_sessions = ("open_30", "morning", "midday", "power_hour", "close")
        df = df[df["session"].isin(rth_sessions)]
    return df.reset_index(drop=True)


def resample_bars(df_1m: pd.DataFrame, timeframe: str = "5min") -> pd.DataFrame:
    """Resample 1-min bars to a higher timeframe ('5min', '15min', '1h')."""
    if df_1m.empty:
        return df_1m
    g = df_1m.set_index("ts_utc").groupby(pd.Grouper(freq=timeframe))
    out = pd.DataFrame({
        "open": g["open"].first(),
        "high": g["high"].max(),
        "low": g["low"].min(),
        "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).dropna().reset_index()
    out["symbol"] = df_1m["symbol"].iloc[0]
    # Re-tag sessions on the resampled timestamps
    from .session_tagger import tag_sessions_df
    out = tag_sessions_df(out)
    out["news_block"] = False
    return out[[c for c in BAR_COLUMNS if c in out.columns]]

"""
Databento fetcher for real MNQ 1-minute historical bars.

REQUIRES:
    pip install databento
    export DATABENTO_API_KEY=db-...   (free signup gives $125 credits, enough
                                       for several years of MNQ 1-min)

Usage:
    python -m apex_mnq.data.fetch_databento --start 2022-01-03 --end 2025-12-31

Cost estimate for 4 years of MNQ 1-min OHLCV: < $5 of credits.
"""
from __future__ import annotations
import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd

from .schema import BAR_COLUMNS
from .mnq_loader import save_mnq, DEFAULT_STORE
from .session_tagger import tag_sessions_df


def fetch(start: str, end: str, symbol: str = "MNQ.c.0") -> pd.DataFrame:
    """Pull continuous front-month MNQ 1-min bars from Databento.

    Symbol 'MNQ.c.0' = continuous front-month, volume-weighted roll.
    Schema 'ohlcv-1m' on dataset 'GLBX.MDP3' (CME Globex MDP3).
    """
    try:
        import databento as db
    except ImportError:
        print("ERROR: databento package not installed. Run: pip install databento")
        sys.exit(1)

    api_key = os.environ.get("DATABENTO_API_KEY")
    if not api_key:
        print("ERROR: DATABENTO_API_KEY env var not set.")
        print("Sign up at https://databento.com — free tier includes $125 credits.")
        sys.exit(1)

    client = db.Historical(api_key)
    print(f"Fetching {symbol} 1-min bars {start} → {end} from Databento…")
    data = client.timeseries.get_range(
        dataset="GLBX.MDP3",
        schema="ohlcv-1m",
        symbols=[symbol],
        stype_in="continuous",
        start=start,
        end=end,
    )
    df = data.to_df()
    # Databento returns ts_event (ns since epoch). Normalize:
    df = df.reset_index()
    df = df.rename(columns={"ts_event": "ts_utc"})
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], utc=True)
    df["symbol"] = "MNQ"
    df = df[["ts_utc", "open", "high", "low", "close", "volume", "symbol"]].copy()
    df["open"] = df["open"].astype(float)
    df["high"] = df["high"].astype(float)
    df["low"] = df["low"].astype(float)
    df["close"] = df["close"].astype(float)
    df["volume"] = df["volume"].astype(int)
    df = tag_sessions_df(df)
    df["news_block"] = False
    return df[BAR_COLUMNS]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2022-01-03")
    ap.add_argument("--end", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    ap.add_argument("--out", default=str(DEFAULT_STORE))
    args = ap.parse_args()

    df = fetch(args.start, args.end)
    out_path = Path(args.out)
    save_mnq(df, out_path)
    print(f"Saved {len(df):,} bars → {out_path}")
    print(f"Date range: {df['ts_utc'].min()} → {df['ts_utc'].max()}")
    print(f"Sessions: {df['session'].value_counts().to_dict()}")


if __name__ == "__main__":
    main()

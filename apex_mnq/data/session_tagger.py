"""Session tagging for MNQ bars (timezone-aware America/New_York)."""
from __future__ import annotations
import pandas as pd

ET = "America/New_York"


def tag_session(ts: pd.Timestamp) -> str:
    """Return the session tag for a single UTC-aware timestamp.

    All time comparisons are done in America/New_York, which correctly handles
    DST. Weekends and the CME daily break (17:00–18:00 ET) are tagged 'closed'.
    """
    if ts.tzinfo is None:
        raise ValueError("Timestamp must be timezone-aware")
    et = ts.tz_convert(ET)
    dow = et.dayofweek  # Mon=0..Sun=6
    minute_of_day = et.hour * 60 + et.minute

    # Weekend close: Fri 17:00 ET → Sun 18:00 ET (CME)
    if dow == 5:  # Saturday
        return "closed"
    if dow == 6 and minute_of_day < 18 * 60:  # Sunday before 18:00 ET
        return "closed"
    if dow == 4 and minute_of_day >= 17 * 60:  # Friday after 17:00 ET
        return "closed"
    # Daily break Mon-Thu 17:00-18:00 ET
    if dow in (0, 1, 2, 3) and 17 * 60 <= minute_of_day < 18 * 60:
        return "closed"

    # Within trading day windows (ET)
    if minute_of_day < 4 * 60:
        return "overnight"
    if minute_of_day < 9 * 60 + 30:
        return "premkt"
    if minute_of_day < 10 * 60:
        return "open_30"
    if minute_of_day < 12 * 60:
        return "morning"
    if minute_of_day < 14 * 60:
        return "midday"
    if minute_of_day < 15 * 60:
        return "power_hour"
    if minute_of_day < 16 * 60:
        return "close"
    if minute_of_day < 18 * 60:
        return "after_hours"
    return "overnight"


def tag_sessions_df(df: pd.DataFrame, ts_col: str = "ts_utc") -> pd.DataFrame:
    """Vectorized session tagging for a bar DataFrame. Adds 'session' column."""
    if df.empty:
        df["session"] = []
        return df
    ts = pd.to_datetime(df[ts_col], utc=True)
    et = ts.dt.tz_convert(ET)
    dow = et.dt.dayofweek
    mod = et.dt.hour * 60 + et.dt.minute

    session = pd.Series("overnight", index=df.index, dtype="object")

    # Closed windows
    sat = dow == 5
    sun_early = (dow == 6) & (mod < 18 * 60)
    fri_late = (dow == 4) & (mod >= 17 * 60)
    weekday_break = dow.isin([0, 1, 2, 3]) & (mod >= 17 * 60) & (mod < 18 * 60)
    closed_mask = sat | sun_early | fri_late | weekday_break
    session[closed_mask] = "closed"

    open_mask = ~closed_mask
    session[open_mask & (mod < 4 * 60)] = "overnight"
    session[open_mask & (mod >= 4 * 60) & (mod < 9 * 60 + 30)] = "premkt"
    session[open_mask & (mod >= 9 * 60 + 30) & (mod < 10 * 60)] = "open_30"
    session[open_mask & (mod >= 10 * 60) & (mod < 12 * 60)] = "morning"
    session[open_mask & (mod >= 12 * 60) & (mod < 14 * 60)] = "midday"
    session[open_mask & (mod >= 14 * 60) & (mod < 15 * 60)] = "power_hour"
    session[open_mask & (mod >= 15 * 60) & (mod < 16 * 60)] = "close"
    session[open_mask & (mod >= 16 * 60) & (mod < 18 * 60)] = "after_hours"
    session[open_mask & (mod >= 18 * 60)] = "overnight"

    df = df.copy()
    df["session"] = session.values
    return df

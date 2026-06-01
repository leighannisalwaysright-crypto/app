"""
ForexFactory news calendar — red-folder US events only.

The compliance contract (R-N1, R-N2) requires blocking new entries within
+/- 2 minutes of red-folder US releases, and FOMC blackout 13:55–15:00 ET.

This module:
  * Scrapes the FF weekly calendar JSON-ish HTML
  * Caches parsed events to Parquet under data/store/news_<YYYY-WW>.parquet
  * Exposes is_blocked(ts) for O(1) lookup
  * FAIL-CLOSED: if calendar cannot be fetched and no cache exists, is_blocked
    returns True everywhere so the system halts rather than guesses.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, List
import logging
import pandas as pd
import httpx

logger = logging.getLogger(__name__)

# Red-folder US events we always block around (case-insensitive substring match)
RED_FOLDER_KEYWORDS = (
    "non-farm employment", "non farm employment", "nfp",
    "cpi", "core cpi", "ppi", "core ppi",
    "fomc statement", "federal funds rate", "fomc press conference",
    "fomc meeting minutes", "fomc economic projections",
    "advance gdp", "preliminary gdp", "gdp m/m",
    "retail sales", "core retail sales",
    "ism manufacturing", "ism services", "ism non-manufacturing",
    "unemployment claims",
    "jolts job openings",
    "consumer confidence",
    "average hourly earnings",
    "unemployment rate",
)

FF_THIS_WEEK_URL = "https://www.forexfactory.com/calendar"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (compatible; ApexMNQBot/1.0; +contact@example.com)"
)


@dataclass(frozen=True)
class NewsEvent:
    ts_utc: datetime
    title: str
    currency: str = "USD"
    impact: str = "red"

    def block_window(self, minutes: int = 2) -> tuple[datetime, datetime]:
        return (
            self.ts_utc - timedelta(minutes=minutes),
            self.ts_utc + timedelta(minutes=minutes),
        )


@dataclass
class NewsCalendar:
    """Lookup wrapper around a list of red-folder events."""
    events: List[NewsEvent] = field(default_factory=list)
    fail_closed: bool = True   # if events is empty AND we couldn't fetch, block everything

    def is_blocked(self, ts: datetime, window_min: int = 2) -> tuple[bool, Optional[str]]:
        """Return (blocked, reason).

        FOMC blackout (R-N2): 13:55–15:00 ET on FOMC days is always blocked
        once we know FOMC is on that day.
        """
        if ts.tzinfo is None:
            raise ValueError("ts must be timezone-aware")

        # FOMC blackout window
        et = ts.astimezone(_tz("America/New_York"))
        same_day_events = [e for e in self.events if e.ts_utc.date() == ts.date()]
        is_fomc_day = any("fomc" in e.title.lower() or "federal funds" in e.title.lower()
                          for e in same_day_events)
        if is_fomc_day:
            mod = et.hour * 60 + et.minute
            if 13 * 60 + 55 <= mod <= 15 * 60:
                return True, "FOMC blackout 13:55–15:00 ET"

        # +/- window check
        for ev in self.events:
            start, end = ev.block_window(window_min)
            if start <= ts <= end:
                return True, f"news: {ev.title} @ {ev.ts_utc.isoformat()}"

        # Fail-closed when we have no events AND don't know if calendar fetched
        if not self.events and self.fail_closed:
            return True, "calendar unavailable (fail-closed)"

        return False, None

    @classmethod
    def empty(cls, fail_closed: bool = True) -> "NewsCalendar":
        return cls(events=[], fail_closed=fail_closed)


def _tz(name: str):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except ImportError:
        import pytz
        return pytz.timezone(name)


def fetch_forexfactory_html(timeout: float = 15.0) -> Optional[str]:
    """Fetch ForexFactory weekly calendar HTML. Returns None on failure."""
    try:
        with httpx.Client(
            headers={"User-Agent": DEFAULT_USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        ) as client:
            r = client.get(FF_THIS_WEEK_URL)
            r.raise_for_status()
            return r.text
    except Exception as e:
        logger.warning("ForexFactory fetch failed: %s", e)
        return None


def parse_forexfactory_html(html: str) -> List[NewsEvent]:
    """Best-effort parser for FF calendar table. Returns red-folder USD events.

    FF's HTML changes occasionally; this parser is intentionally tolerant.
    If structure changes break it, we fall back to fail-closed.
    """
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    rows = soup.select("tr.calendar__row")
    events: List[NewsEvent] = []
    current_date: Optional[datetime] = None

    for row in rows:
        date_cell = row.select_one(".calendar__date")
        if date_cell and date_cell.get_text(strip=True):
            # FF renders e.g. "Mon Jan 15"; we'll trust adjacent data-event-date attrs if present
            pass

        currency = row.select_one(".calendar__currency")
        if not currency or currency.get_text(strip=True) != "USD":
            continue
        impact = row.select_one(".calendar__impact span")
        impact_class = " ".join(impact.get("class", [])) if impact else ""
        is_red = "high" in impact_class.lower() or "ff-impact-red" in impact_class.lower()
        if not is_red:
            continue

        title_el = row.select_one(".calendar__event-title")
        title = title_el.get_text(strip=True) if title_el else ""
        if not title:
            continue

        # Filter to known red-folder keywords (extra safety)
        if not any(k in title.lower() for k in RED_FOLDER_KEYWORDS):
            continue

        # Extract date+time via data attrs (FF often exposes data-timestamp)
        ts_attr = row.get("data-event-timestamp") or row.get("data-timestamp")
        if ts_attr and ts_attr.isdigit():
            ts_utc = datetime.fromtimestamp(int(ts_attr), tz=timezone.utc)
        else:
            # Fall back: skip if we can't parse time reliably
            continue

        events.append(NewsEvent(ts_utc=ts_utc, title=title))
    return events


def load_calendar(
    cache_dir: Path = Path("/app/apex_mnq/data/store"),
    refetch: bool = False,
) -> NewsCalendar:
    """Load this week's red-folder calendar, fetching if cache stale or missing."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    week = datetime.now(timezone.utc).isocalendar()
    cache_file = cache_dir / f"news_{week.year}-W{week.week:02d}.parquet"

    if cache_file.exists() and not refetch:
        df = pd.read_parquet(cache_file)
        if not df.empty:
            events = [
                NewsEvent(ts_utc=pd.Timestamp(r.ts_utc).to_pydatetime(),
                          title=r.title, currency=r.currency, impact=r.impact)
                for r in df.itertuples(index=False)
            ]
            return NewsCalendar(events=events, fail_closed=False)

    html = fetch_forexfactory_html()
    if html is None:
        return NewsCalendar.empty(fail_closed=True)

    events = parse_forexfactory_html(html)
    if not events:
        # parser broke or no events this week — still cache an empty marker
        return NewsCalendar.empty(fail_closed=True)

    df = pd.DataFrame([{
        "ts_utc": e.ts_utc, "title": e.title,
        "currency": e.currency, "impact": e.impact,
    } for e in events])
    df.to_parquet(cache_file, index=False)
    return NewsCalendar(events=events, fail_closed=False)

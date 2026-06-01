"""
Apex MNQ Data Layer

Canonical OHLCV schema and session/news tagging utilities for backtesting and
live trading. All timestamps are timezone-aware UTC internally; converted to
'America/New_York' for session tagging and display.
"""
from .schema import Bar, BAR_COLUMNS, SESSION_TAGS
from .mnq_loader import load_mnq, save_mnq
from .session_tagger import tag_session
from .news_calendar import NewsCalendar, NewsEvent
from .synthetic_data import generate_synthetic_mnq

__all__ = [
    "Bar",
    "BAR_COLUMNS",
    "SESSION_TAGS",
    "load_mnq",
    "save_mnq",
    "tag_session",
    "NewsCalendar",
    "NewsEvent",
    "generate_synthetic_mnq",
]

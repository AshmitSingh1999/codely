"""Today, where the user is. In Docker the server's own clock is UTC, so the browser sends its time zone with each request."""

from contextvars import ContextVar
from datetime import datetime
from zoneinfo import ZoneInfo

ZONE = ContextVar("zone", default=None)


def use(name):
    """Remember the browser's time zone for this request."""
    try:
        ZONE.set(ZoneInfo(name or ""))
    except (ValueError, OSError, LookupError):
        ZONE.set(None)


def today():
    return datetime.now(ZONE.get()).date()


def stamp():
    """Now, to the second, for "updated" columns."""
    return datetime.now().isoformat(timespec="seconds")

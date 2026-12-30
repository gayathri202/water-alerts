"""Time helpers. Everything is in India Standard Time (UTC+05:30)."""

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist() -> datetime:
    return datetime.now(IST)


def to_ist(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def fmt(dt: datetime) -> str:
    """'Wed 23 Dec, 10 AM' style, for messages."""
    dt = to_ist(dt)
    hour = dt.strftime("%I").lstrip("0") or "12"
    minute = "" if dt.minute == 0 else dt.strftime(":%M")
    ampm = dt.strftime("%p")
    if dt.hour == 12 and dt.minute == 0:
        clock = "12 noon"
    else:
        clock = f"{hour}{minute} {ampm}"
    return f"{dt.strftime('%a')} {dt.day} {dt.strftime('%b')}, {clock}"

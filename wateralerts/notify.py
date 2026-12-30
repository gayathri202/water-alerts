"""Alert wording and the pluggable delivery layer.

The web page is the first channel: it shows cuts by area and offers each one
as a ready WhatsApp message (``share_text``) that colony and apartment group
admins can forward.

For a push channel later (WhatsApp Business API, Telegram, SMS, email), write
a class with a ``send(address, text)`` method and run ``send_due`` on a
schedule. It sends one heads-up per person per cut, at 7 PM the evening
before (or straight away if the notice came later than that), and a follow-up
if a cut they were warned about is postponed.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

from .events import Event
from .timeutil import fmt, to_ist

EVENING_HOUR = 19  # 7 PM IST the day before


def window_text(e: Event) -> str:
    start = to_ist(e.start)
    if e.confidence == "day":
        hrs = f" for {e.hours:g} hours" if e.hours else ""
        return f"{fmt(start).split(',')[0]}{hrs}, times not given yet"
    if e.end is None:
        return f"from {fmt(start)}"
    end = to_ist(e.end)
    end_txt = fmt(end) if end.date() != start.date() else fmt(end).split(", ", 1)[1]
    hrs = f" ({e.hours:g} hours)" if e.hours else ""
    return f"{fmt(start)} to {end_txt}{hrs}"


def share_text(e: Event, area_name: str | None = None, page_url: str | None = None) -> str:
    """The message a group admin forwards on WhatsApp."""
    where = f"in {area_name}" if area_name else "in parts of Hyderabad"
    if e.status == "postponed":
        lines = [f"Water cut {where} on {fmt(e.start).split(',')[0]} is postponed",
                 "The water board says a new date will be announced."]
    else:
        lines = [f"No water supply {where}", window_text(e)]
        if e.reason:
            lines.append(e.reason.rstrip(".") + ".")
        lines.append("Store water the evening before.")
    src = e.sources[0]
    lines.append(f"Source: {src['url']}")
    if page_url:
        lines.append(f"Check your area: {page_url}")
    return "\n".join(lines)


class Notifier(Protocol):
    def send(self, address: str, text: str) -> None: ...


class ConsoleNotifier:
    """Prints alerts. Useful for trying the schedule out."""

    def send(self, address: str, text: str) -> None:
        print(f"--- to {address} ---\n{text}\n")


class OutboxNotifier:
    """Appends alerts to a JSON-lines file for another program to deliver."""

    def __init__(self, path: str):
        self.path = path

    def send(self, address: str, text: str) -> None:
        import json
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"to": address, "text": text}, ensure_ascii=False) + "\n")


def heads_up_time(e: Event) -> datetime:
    """7 PM the day before the cut, or the announcement time if later."""
    start = to_ist(e.start)
    if e.confidence == "day":
        start = start.replace(hour=6)  # assume an early start when no time was given
    evening = (start - timedelta(days=1)).replace(hour=EVENING_HOUR, minute=0, second=0, microsecond=0)
    if evening >= start:  # cut starts before 7 PM the day before can't happen, but be safe
        evening = start - timedelta(hours=3)
    return max(evening, to_ist(e.announced))


def due_alerts(events: list[Event], subscribers: list[dict], was_sent, now: datetime):
    """Yield (subscriber, event, kind) for alerts that should go out now."""
    now = to_ist(now)
    for e in events:
        ends = to_ist(e.ends)
        for s in subscribers:
            if s["area_id"] not in e.area_ids:
                continue
            if e.status == "scheduled":
                if heads_up_time(e) <= now < ends and not was_sent(s["id"], e.id, "heads_up"):
                    yield s, e, "heads_up"
            elif e.status == "postponed":
                if was_sent(s["id"], e.id, "heads_up") and not was_sent(s["id"], e.id, "postponed"):
                    yield s, e, "postponed"


def send_due(store, events: list[Event], notifiers: dict[str, Notifier], now: datetime,
             area_names: dict[str, str] | None = None) -> int:
    """Send what's due through the subscriber's channel. Returns how many were sent."""
    n = 0
    for s, e, kind in list(due_alerts(events, store.subscribers(), store.was_sent, now)):
        notifier = notifiers.get(s["channel"])
        if notifier is None:
            continue
        notifier.send(s["address"], share_text(e, (area_names or {}).get(s["area_id"])))
        store.mark_sent(s["id"], e.id, kind, now)
        n += 1
    return n

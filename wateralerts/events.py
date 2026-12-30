"""Group notices into shutdown events.

Several papers (and follow-up stories) report the same shutdown, and the
board sometimes postpones one. An *event* is one shutdown: a time window,
the areas it hits, and every notice that mentions it.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from .areas import fold, notice_area_ids
from .parser import Notice


@dataclass
class Event:
    id: str
    start: datetime
    end: Optional[datetime]
    areas: list[str]
    reason: str
    status: str = "scheduled"  # scheduled | postponed
    confidence: str = "high"
    area_ids: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    duration: Optional[float] = None  # from a notice that gave only the day

    @property
    def hours(self) -> Optional[float]:
        return (self.end - self.start).total_seconds() / 3600 if self.end else self.duration

    @property
    def ends(self) -> datetime:
        """When the cut is over, for deciding what is upcoming."""
        if self.end:
            return self.end
        return self.start + (timedelta(days=1) if self.confidence == "day" else timedelta(hours=6))

    @property
    def announced(self) -> datetime:
        return min(datetime.fromisoformat(s["published"]) for s in self.sources)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "start": self.start.isoformat(),
            "end": self.end.isoformat() if self.end else None,
            "hours": round(self.hours, 1) if self.hours else None,
            "areas": self.areas,
            "area_ids": self.area_ids,
            "reason": self.reason,
            "status": self.status,
            "confidence": self.confidence,
            "announced": self.announced.isoformat(),
            "sources": self.sources,
        }


def _keys(areas: list[str]) -> set[str]:
    return {fold(a) for a in areas if fold(a)}


def overlap(a: list[str], b: list[str]) -> float:
    ka, kb = _keys(a), _keys(b)
    if not ka or not kb:
        return 0.0
    return len(ka & kb) / min(len(ka), len(kb))


def _ident(area: str, index: dict[str, str]) -> str:
    k = fold(area)
    return index.get(k, k)


def _source(n: Notice) -> dict:
    return {"url": n.url, "title": n.title, "source": n.source, "published": n.published.isoformat()}


def _url_key(url: str) -> str:
    """Same article seen as https://www.x.com/a/ and https://x.com/a."""
    u = re.sub(r"^https?://(www\.)?", "", url.split("?")[0].split("#")[0])
    return u.rstrip("/").removesuffix("/amp")


def build_events(notices: list[Notice], gazetteer: list[dict] | None = None) -> list[Event]:
    """Notices in any order -> events, oldest first."""
    from .areas import load_gazetteer
    gaz = load_gazetteer() if gazetteer is None else gazetteer
    # Spelling -> place id, so "Shaikpet" and "Sheikhpet" count as one area.
    index = {fold(x): g["id"] for g in gaz for x in [g["name"], *g.get("aliases", [])]}
    events: list[Event] = []
    for n in sorted(notices, key=lambda n: n.published):
        if n.kind == "planned" and n.start is not None:
            def same_slot(e):
                if "day" in (e.confidence, n.confidence):
                    return e.start.date() == n.start.date()  # one report gave only the day
                return abs(e.start - n.start) <= timedelta(hours=3)

            same = next(
                (e for e in events
                 if same_slot(e) and (overlap(e.areas, n.areas) >= 0.4 or not n.areas or not e.areas)),
                None,
            )
            if same is None:
                eid = hashlib.sha1(f"{n.start.isoformat()}|{n.url}".encode()).hexdigest()[:10]
                events.append(Event(eid, n.start, n.end, list(n.areas), n.reason,
                                    confidence=n.confidence, sources=[_source(n)], duration=n.duration))
            else:
                if any(_url_key(x["url"]) == _url_key(n.url) for x in same.sources):
                    continue  # same story seen twice (two feeds, or feed and page)
                same.sources.append(_source(n))
                # A later notice may list more areas or fix the end time.
                have = {_ident(a, index) for a in same.areas}
                for a in n.areas:
                    if _ident(a, index) not in have:
                        same.areas.append(a)
                        have.add(_ident(a, index))
                if same.confidence == "day" and n.confidence != "day":
                    same.start, same.end = n.start, n.end  # a later report gave the times
                elif same.end is None and n.end is not None and n.confidence != "day":
                    same.end = n.end
                if not same.reason:
                    same.reason = n.reason
                if n.confidence == "high" or (same.confidence == "day" and n.confidence == "low"):
                    same.confidence = n.confidence
                if same.status == "postponed" and n.published > max(
                        datetime.fromisoformat(s["published"]) for s in same.sources[:-1]):
                    same.status = "scheduled"  # re-announced for the same slot
        elif n.kind == "postponed":
            pub = n.published
            candidates = [e for e in events
                          if e.status == "scheduled" and e.start >= pub - timedelta(hours=12)
                          and e.announced >= pub - timedelta(days=10)
                          and (overlap(e.areas, n.areas) >= 0.4 or not n.areas)]
            if candidates:
                e = min(candidates, key=lambda e: e.start)
                e.status = "postponed"
                e.sources.append(_source(n))
    for e in events:
        e.area_ids = notice_area_ids(e.areas, gaz)
    return events

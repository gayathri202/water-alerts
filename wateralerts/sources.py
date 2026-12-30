"""Where shutdown notices come from, and how to read them.

HMWSSB first posts a notice on X (@HMWSSBOnline) and sends it to the press.
X can't be read without a paid API, and the board's website
(hyderabadwater.gov.in) has no machine-readable notice list, so the watcher
reads the newspapers' RSS feeds, which carry the full press-release text.

Telangana Today's tag feeds were checked on 30 Dec 2026: each returns full
article text (content:encoded) going back months, and they carried every
December 2026 shutdown notice. Add more feeds to FEEDS once checked.
"""

from __future__ import annotations

import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime

from .timeutil import IST

FEEDS = [
    # (source name, feed URL)
    ("telanganatoday", "https://telanganatoday.com/tag/hmwssb/feed"),
    ("telanganatoday", "https://telanganatoday.com/tag/hyderabad-water-supply/feed"),
    ("telanganatoday", "https://telanganatoday.com/tag/drinking-water-supply/feed"),
]

USER_AGENT = "Mozilla/5.0 (compatible; HyderabadWaterAlerts/0.1)"

_NS = {"content": "http://purl.org/rss/1.0/modules/content/"}


@dataclass
class FeedItem:
    source: str
    url: str
    title: str
    published: datetime
    body: str  # HTML


def parse_feed(xml_text: str, source: str) -> list[FeedItem]:
    root = ET.fromstring(xml_text.lstrip())
    items = []
    for it in root.iter("item"):
        link = (it.findtext("link") or "").strip()
        title = (it.findtext("title") or "").strip()
        pub_raw = it.findtext("pubDate")
        try:
            pub = parsedate_to_datetime(pub_raw).astimezone(IST) if pub_raw else None
        except (TypeError, ValueError):
            pub = None
        if not link or pub is None:
            continue
        content = it.find("content:encoded", _NS)
        body = content.text if content is not None and content.text else (it.findtext("description") or "")
        items.append(FeedItem(source, link, title, pub, body))
    return items


def fetch(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch_all(feeds=FEEDS) -> tuple[list[FeedItem], list[str]]:
    """Fetch every feed. Returns (items deduplicated by URL, error messages)."""
    items: dict[str, FeedItem] = {}
    errors = []
    for source, url in feeds:
        try:
            for item in parse_feed(fetch(url), source):
                items.setdefault(item.url, item)
        except Exception as e:  # one bad feed must not stop the others
            errors.append(f"{url}: {e}")
    return list(items.values()), errors

"""Where shutdown notices come from, and how to read them.

HMWSSB first posts a notice on X (@HMWSSBOnline) and sends it to the press.
X can't be read without a paid API, and the board's website
(hyderabadwater.gov.in) has no machine-readable notice list, so the watcher
reads the newspapers' RSS feeds, which carry the full press-release text.

Telangana Today's tag feeds carry full article text going back months.
Siasat, The Hans India and The New Indian Express feeds were added on
30 Dec 2026; the Hans and NIE feeds hold only a day or a few days, which is
fine because the watcher reads them every 30 minutes and keeps every item.
"""

from __future__ import annotations

import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime

from .timeutil import IST

FEEDS = [
    # (source name, feed URL). All checked on 30 Dec 2026: each gives the full
    # article text in the feed, so no article page has to be fetched.
    ("telanganatoday", "https://telanganatoday.com/tag/hmwssb/feed"),
    ("telanganatoday", "https://telanganatoday.com/tag/hyderabad-water-supply/feed"),
    ("telanganatoday", "https://telanganatoday.com/tag/drinking-water-supply/feed"),
    ("siasat", "https://www.siasat.com/tag/hmwssb/feed/"),          # about 2 months of HMWSSB stories
    ("siasat", "https://www.siasat.com/news/hyderabad/feed/"),      # all Hyderabad news, about 2 days
    ("thehansindia", "https://www.thehansindia.com/category/news/cities/hyderabad/google_feeds.xml"),  # about 1 day
    ("newindianexpress", "https://www.newindianexpress.com/cities/hyderabad/rssfeed/?id=182&getXmlFeed=true"),  # about 5 days
]
# Not used: The Hindu's and Deccan Chronicle's feeds carry only a summary, and
# their article pages refused automated reading when checked.

SOURCE_NAMES = {
    "telanganatoday": "Telangana Today",
    "siasat": "Siasat",
    "thehansindia": "The Hans India",
    "newindianexpress": "The New Indian Express",
}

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

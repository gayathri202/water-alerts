"""SQLite storage.

Feeds only show recent stories, so every item seen is kept here; events are
rebuilt from all stored items on each run, which keeps the grouping simple
and lets a parser fix apply to old notices too.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from .timeutil import now_ist

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    url TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    published TEXT NOT NULL,
    body TEXT NOT NULL,
    first_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS subscribers (
    id TEXT PRIMARY KEY,         -- e.g. "whatsapp:+91..." or "web:<random>"
    channel TEXT NOT NULL,
    address TEXT NOT NULL,
    area_id TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deliveries (
    subscriber_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    kind TEXT NOT NULL,          -- heads_up | postponed
    sent_at TEXT NOT NULL,
    PRIMARY KEY (subscriber_id, event_id, kind)
);
"""


class Store:
    def __init__(self, path: str | Path = "wateralerts.db"):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    # items
    def add_item(self, url, source, title, published: datetime, body, seen: datetime | None = None) -> bool:
        """Store an item. Returns True if it was new."""
        cur = self.db.execute(
            "INSERT OR IGNORE INTO items VALUES (?,?,?,?,?,?)",
            (url, source, title, published.isoformat(), body, (seen or now_ist()).isoformat()),
        )
        self.db.commit()
        return cur.rowcount == 1

    def items(self):
        for r in self.db.execute("SELECT * FROM items ORDER BY published"):
            yield dict(r) | {"published": datetime.fromisoformat(r["published"]),
                             "first_seen": datetime.fromisoformat(r["first_seen"])}

    # subscribers (for a future push channel)
    def subscribe(self, sub_id: str, channel: str, address: str, area_id: str):
        self.db.execute(
            "INSERT OR REPLACE INTO subscribers VALUES (?,?,?,?,?)",
            (sub_id, channel, address, area_id, now_ist().isoformat()),
        )
        self.db.commit()

    def unsubscribe(self, sub_id: str):
        self.db.execute("DELETE FROM subscribers WHERE id=?", (sub_id,))
        self.db.commit()

    def subscribers(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM subscribers")]

    def was_sent(self, sub_id, event_id, kind) -> bool:
        return self.db.execute(
            "SELECT 1 FROM deliveries WHERE subscriber_id=? AND event_id=? AND kind=?",
            (sub_id, event_id, kind)).fetchone() is not None

    def mark_sent(self, sub_id, event_id, kind, when: datetime | None = None):
        self.db.execute("INSERT OR IGNORE INTO deliveries VALUES (?,?,?,?)",
                        (sub_id, event_id, kind, (when or now_ist()).isoformat()))
        self.db.commit()

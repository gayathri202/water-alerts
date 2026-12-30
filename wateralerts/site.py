"""Build the web page: one self-contained HTML file.

The data is embedded in the page, so it works from a plain file, any static
host (GitHub Pages, Netlify, Cloudflare Pages) or a phone, with no server.
Re-run the build after each check of the feeds.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from .events import Event
from .timeutil import now_ist

TEMPLATE = Path(__file__).resolve().parent / "page.html"


def page_data(events: list[Event], gazetteer: list[dict], now: datetime | None = None,
              keep_days: int = 45, page_url: str = "", demo: bool = False) -> dict:
    now = now or now_ist()
    cutoff = now - timedelta(days=keep_days)
    # Only what was known at `now` (matters when building a demo for a past date).
    keep = [e for e in events if (e.end or e.start) >= cutoff and e.announced <= now]
    used = {i for e in keep for i in e.area_ids}
    places = [{"id": g["id"], "name": g["name"], "aliases": g.get("aliases", [])}
              for g in gazetteer]
    return {
        "generated": now.isoformat(),
        "page_url": page_url,
        "events": [e.to_dict() for e in sorted(keep, key=lambda e: e.start)],
        "places": places,
        "places_with_cuts": sorted(used),
        "demo_now": now.isoformat() if demo else None,
    }


def render(data: dict) -> str:
    html = TEMPLATE.read_text(encoding="utf-8")
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return html.replace("/*__DATA__*/null", blob)


def build_site(events, gazetteer, out_dir: str | Path, now: datetime | None = None, page_url: str = "",
               demo: bool = False) -> Path:
    """Write index.html and notices.json. ``demo`` freezes the page's clock at ``now``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    data = page_data(events, gazetteer, now, page_url=page_url, demo=demo)
    (out / "index.html").write_text(render(data), encoding="utf-8")
    (out / "notices.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return out / "index.html"

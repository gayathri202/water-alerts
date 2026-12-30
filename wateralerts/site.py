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
from .sources import SOURCE_NAMES
from .timeutil import now_ist

TEMPLATE = Path(__file__).resolve().parent / "page.html"
COORDS = Path(__file__).resolve().parent.parent / "data" / "coords.json"


def load_coords() -> dict:
    try:
        return json.loads(COORDS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def source_health(health: list[dict] | None) -> list[dict]:
    """One line per paper: whether every one of its feeds was read on the last
    check, and when all of them were last read cleanly."""
    by: dict[str, list[dict]] = {}
    for h in health or []:
        by.setdefault(h["source"], []).append(h)
    out = []
    for src, hs in by.items():
        oks = [h.get("last_ok") for h in hs]
        out.append({"source": src, "name": SOURCE_NAMES.get(src, src),
                    "ok": all(not h["error"] for h in hs),
                    "last_ok": min(oks) if all(oks) else None,
                    "items": sum(h["items"] for h in hs)})
    return sorted(out, key=lambda x: x["name"])


def page_data(events: list[Event], gazetteer: list[dict], now: datetime | None = None,
              keep_days: int = 45, page_url: str = "", demo: bool = False,
              health: list[dict] | None = None) -> dict:
    now = now or now_ist()
    cutoff = now - timedelta(days=keep_days)
    # Only what was known at `now` (matters when building a demo for a past date).
    keep = [e for e in events if e.ends >= cutoff and e.announced <= now]
    used = {i for e in keep for i in e.area_ids}
    places = [{"id": g["id"], "name": g["name"], "aliases": g.get("aliases", [])}
              for g in gazetteer]
    return {
        "generated": now.isoformat(),
        "page_url": page_url,
        "events": [_known(e.to_dict(), now) for e in sorted(keep, key=lambda e: e.start)],
        "places": places,
        "places_with_cuts": sorted(used),
        "demo_now": now.isoformat() if demo else None,
        "source_names": SOURCE_NAMES,
        "health": source_health(health),
        "context": _context(keep, {g["id"]: g["name"] for g in gazetteer}),
        # Map positions, only for places named in the cuts on the page.
        "coords": {i: c for i, c in load_coords().items() if i in used and c},
    }


def _context(events: list[Event], names: dict[str, str], n: int = 3) -> dict:
    """For each place, the places most often listed next to it. Colony names repeat
    across the city, so this helps people see whether a notice means their one."""
    from collections import Counter
    co: dict[str, Counter] = {}
    for e in events:
        ids = list(dict.fromkeys(e.area_ids))
        for i in ids:
            c = co.setdefault(i, Counter())
            c.update(j for j in ids if j != i)
    return {i: [names.get(j, j) for j, _ in c.most_common(n)] for i, c in co.items() if c}


def _known(d: dict, now: datetime) -> dict:
    """Drop reports published after `now` (only matters for a demo of a past date)."""
    d["sources"] = [s for s in d["sources"] if datetime.fromisoformat(s["published"]) <= now] or d["sources"][:1]
    return d


def render(data: dict) -> str:
    html = TEMPLATE.read_text(encoding="utf-8")
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return html.replace("/*__DATA__*/null", blob)


def build_site(events, gazetteer, out_dir: str | Path, now: datetime | None = None, page_url: str = "",
               demo: bool = False, health: list[dict] | None = None) -> Path:
    """Write index.html and notices.json. ``demo`` freezes the page's clock at ``now``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    data = page_data(events, gazetteer, now, page_url=page_url, demo=demo, health=health)
    (out / "index.html").write_text(render(data), encoding="utf-8")
    (out / "notices.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return out / "index.html"

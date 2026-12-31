"""Command line: python -m wateralerts <command>

  check       fetch the feeds, store new items, rebuild the web page
  build       rebuild the web page from stored items (no network)
  import      load saved feed files / articles.json into the store
  show        list shutdown events in the store
  area NAME   look up an area name in the gazetteer
  send-due    send heads-up alerts that are due (for a future push channel)
  run         check every 30 minutes, forever
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from .areas import extend_gazetteer, find_area, load_gazetteer
from .events import build_events
from .notify import ConsoleNotifier, OutboxNotifier, send_due, window_text
from .parser import parse_item
from .site import build_site
from .sources import FEEDS, SOURCE_NAMES, fetch_all, parse_feed
from .store import Store
from .timeutil import now_ist, to_ist


def load_events(store: Store, with_places: bool = False):
    notices = [parse_item(i["url"], i["title"], i["body"], i["published"], i["source"]) for i in store.items()]
    # Area names that no earlier notice used become places too, so they can be searched.
    gaz = extend_gazetteer(load_gazetteer(), [a for n in notices if n.kind in ("planned", "postponed", "ongoing")
                                              for a in n.areas])
    events = build_events(notices, gaz)
    return (events, gaz) if with_places else events


def cmd_check(args, store, fetcher=None):
    """Read every feed. Publish only when all of them were read; otherwise keep the
    last good page (its age then shows a stale-data warning) and fail loudly."""
    items, health = fetch_all(FEEDS, fetcher=fetcher, retry_wait=getattr(args, "retry_wait", 15))
    new = sum(store.add_item(i.url, i.source, i.title, i.published, i.body) for i in items)
    when = now_ist()
    for rec in health:
        store.record_health(rec, when)
    failed = [r for r in health if not r["ok"]]
    print(f"{len(items)} items read from {len(health) - len(failed)} of {len(health)} feeds, {new} new")
    if failed:
        for r in failed:
            print(f"feed error: {r['url']}: {r['error']}", file=sys.stderr)
        print("Not publishing: a feed could not be read, so cuts could be missing.", file=sys.stderr)
        return 2
    cmd_build(args, store)
    return 0


def cmd_build(args, store):
    events, places = load_events(store, with_places=True)
    now = to_ist(datetime.fromisoformat(args.now)) if getattr(args, "now", None) else now_ist()
    path = build_site(events, places, args.out, now=now, page_url=args.page_url or "",
                      demo=bool(getattr(args, "now", None)), health=store.feed_health())
    print(f"page written: {path} ({len(events)} events)")
    return 0


def cmd_import(args, store):
    n = 0
    for p in args.paths:
        text = Path(p).read_text(encoding="utf-8")
        if p.endswith(".json"):
            for a in json.loads(text):
                pub = datetime.fromisoformat(a["published"])
                n += store.add_item(a["url"], a["source"], a["title"], pub, a["text"], seen=pub)
        else:
            prefix = Path(p).name.split("_")[0]  # siasat_hmwssb_feed_... -> siasat
            source = prefix if prefix in SOURCE_NAMES else args.source
            for i in parse_feed(text, source):
                n += store.add_item(i.url, i.source, i.title, i.published, i.body, seen=i.published)
    print(f"{n} new items stored")
    return 0


def cmd_show(args, store):
    for e in load_events(store):
        flag = " (POSTPONED)" if e.status == "postponed" else ""
        print(f"{window_text(e)}{flag}\n  {len(e.areas)} areas: {', '.join(e.areas[:8])}{' ...' if len(e.areas) > 8 else ''}"
              f"\n  {e.sources[0]['url']}")
    return 0


def cmd_area(args, store):
    hits = find_area(args.name)
    if not hits:
        print("no match")
    for h in hits:
        print(f"{h['name']}  (id {h['id']}; also written {', '.join(h['aliases']) or '-'})")
    return 0


def cmd_send_due(args, store):
    now = to_ist(datetime.fromisoformat(args.now)) if args.now else now_ist()
    notifiers = {"console": ConsoleNotifier()}
    if args.outbox:
        notifiers["outbox"] = OutboxNotifier(args.outbox)
    names = {g["id"]: g["name"] for g in load_gazetteer()}
    n = send_due(store, load_events(store), notifiers, now, names)
    print(f"{n} alerts sent")
    return 0


def cmd_run(args, store):
    while True:
        try:
            cmd_check(args, store)
        except Exception as e:  # keep running through network trouble
            print("check failed:", e, file=sys.stderr)
        time.sleep(args.every * 60)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wateralerts", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="wateralerts.db", help="SQLite file (default wateralerts.db)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def site_opts(p):
        p.add_argument("--out", default="site", help="folder for the web page (default site)")
        p.add_argument("--page-url", default="", help="public address of the page, added to WhatsApp messages")
        p.add_argument("--now", help="build a demo page frozen at this time (ISO, e.g. 2026-12-22T20:00)")

    site_opts(sub.add_parser("check"))
    site_opts(sub.add_parser("build"))
    p = sub.add_parser("import")
    p.add_argument("paths", nargs="+")
    p.add_argument("--source", default="telanganatoday")
    sub.add_parser("show")
    p = sub.add_parser("area")
    p.add_argument("name")
    p = sub.add_parser("send-due")
    p.add_argument("--now")
    p.add_argument("--outbox", help="also write alerts for channel 'outbox' to this JSON-lines file")
    p = sub.add_parser("run")
    site_opts(p)
    p.add_argument("--every", type=int, default=30, help="minutes between checks")

    args = ap.parse_args(argv)
    store = Store(args.db)
    try:
        return {"check": cmd_check, "build": cmd_build, "import": cmd_import, "show": cmd_show,
                "area": cmd_area, "send-due": cmd_send_due, "run": cmd_run}[args.cmd](args, store)
    finally:
        store.close()

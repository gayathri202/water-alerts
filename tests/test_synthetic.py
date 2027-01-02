"""Tests on made-up notices in tests/synthetic, so they run anywhere, including
on GitHub before every publish. They cover a planned cut, a postponement, a
notice with no times, a notice with no end time, a story that isn't a cut,
a feed that fails, stale data and picking an area.

Run from the project folder:  python -m unittest -v
"""

import argparse
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from wateralerts import cli
from wateralerts.areas import extend_gazetteer, load_gazetteer
from wateralerts.events import build_events
from wateralerts.parser import parse_item
from wateralerts.site import build_site
from wateralerts.sources import FEEDS, parse_feed
from wateralerts.store import Store
from wateralerts.timeutil import IST

HERE = Path(__file__).parent
FEED = (HERE / "synthetic" / "synthetic_feed.xml").read_text(encoding="utf-8")


def ist(s):
    return datetime.fromisoformat(s).replace(tzinfo=IST)


def notices():
    return [parse_item(i.url, i.title, i.body, i.published, i.source) for i in parse_feed(FEED, "synthetic")]


def places(ns=None):
    ns = notices() if ns is None else ns
    return extend_gazetteer(load_gazetteer(), [a for n in ns if n.kind in ("planned", "postponed", "ongoing")
                                                for a in n.areas])


def by_slug(slug):
    return next(n for n in notices() if n.url.endswith(slug))


class TestSampleNotices(unittest.TestCase):
    def test_planned_cut(self):
        n = by_slug("planned-cut-jan-12")
        self.assertEqual(n.kind, "planned")
        self.assertEqual((n.start, n.end), (ist("2027-01-12T06:00"), ist("2027-01-13T06:00")))
        self.assertEqual(n.areas, ["Gachibowli", "Kondapur", "Madhapur", "Anand Nagar", "Hafeezpet"])

    def test_postponement_cancels_the_cut(self):
        events = build_events(notices(), load_gazetteer())
        jan12 = next(e for e in events if e.start == ist("2027-01-12T06:00"))
        self.assertEqual(jan12.status, "postponed")
        self.assertEqual(len(jan12.sources), 2)

    def test_day_without_times(self):
        n = by_slug("day-only-jan-15")
        self.assertEqual((n.kind, n.confidence), ("planned", "day"))
        self.assertEqual(n.start.date(), ist("2027-01-15T00:00").date())
        self.assertEqual(n.areas, ["Kukatpally", "Moosapet", "Balanagar"])

    def test_no_end_time(self):
        n = by_slug("open-end-jan-18")
        self.assertEqual(n.start, ist("2027-01-18T10:00"))
        self.assertIsNone(n.end)
        self.assertEqual(n.confidence, "low")
        self.assertEqual(n.areas, ["Bowenpally", "Begumpet"])

    def test_new_area_becomes_a_place(self):
        # "Kindi Basti" is in no earlier notice, so it isn't in the saved area list.
        base = load_gazetteer(extra=False)
        self.assertFalse(any(p["name"] == "Kindi Basti" for p in base))
        gaz = extend_gazetteer(base, [a for n in notices() for a in n.areas])
        kb = next(p for p in gaz if p["name"] == "Kindi Basti")
        jan20 = next(e for e in build_events(notices(), gaz) if e.start == ist("2027-01-20T10:00"))
        self.assertIn(kb["id"], jan20.area_ids)
        self.assertEqual(len(base), len(load_gazetteer(extra=False)))  # the saved list isn't changed

    def test_added_localities_are_known(self):
        from wateralerts.areas import notice_area_ids
        gaz = load_gazetteer()
        for name in ["Neredmet", "AS Rao Nagar", "ECIL", "Kushaiguda", "Kapra", "Kindi Basthi"]:
            self.assertTrue(notice_area_ids([name], gaz), name)

    def test_added_localities_match_only_whole_names(self):
        from wateralerts.areas import notice_area_ids
        gaz = load_gazetteer()
        koti = next(p["id"] for p in gaz if p["name"] == "Koti")
        self.assertNotIn(koti, notice_area_ids(["Alauddin Koti"], gaz))
        self.assertIn(koti, notice_area_ids(["Koti"], gaz))

    def test_not_a_cut(self):
        self.assertEqual(by_slug("water-bills").kind, "other")


class TestPublishGuard(unittest.TestCase):
    """A check must not publish when any feed failed: missing data isn't 'no cuts'."""

    def run_check(self, fetcher):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        store = Store(Path(d) / "t.db")
        self.addCleanup(store.close)
        args = argparse.Namespace(out=str(Path(d) / "site"), page_url="", now=None, retry_wait=0)
        return cli.cmd_check(args, store, fetcher=fetcher), Path(args.out), store

    def test_failed_feed_blocks_publishing(self):
        bad = FEEDS[1][1]

        def fetcher(url):
            if url == bad:
                raise OSError("connection reset")
            return FEED

        code, out, store = self.run_check(fetcher)
        self.assertNotEqual(code, 0)
        self.assertFalse((out / "index.html").exists())
        h = {r["url"]: r for r in store.feed_health()}
        self.assertIn("connection reset", h[bad]["error"])
        self.assertIsNone(h[bad]["last_ok"])
        self.assertIsNotNone(h[FEEDS[0][1]]["last_ok"])

    def test_retry_recovers(self):
        tries = {}

        def flaky(url):
            tries[url] = tries.get(url, 0) + 1
            if tries[url] == 1 and url == FEEDS[0][1]:
                raise OSError("timed out")
            return FEED

        code, out, _ = self.run_check(flaky)
        self.assertEqual(code, 0)
        data = json.loads((out / "notices.json").read_text(encoding="utf-8"))
        self.assertTrue(data["health"])
        self.assertTrue(all(h["ok"] and h["last_ok"] for h in data["health"]))

    def test_broken_xml_counts_as_failure(self):
        code, out, _ = self.run_check(lambda url: "<html>Service unavailable" if url == FEEDS[2][1] else FEED)
        self.assertNotEqual(code, 0)
        self.assertFalse((out / "index.html").exists())


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestSamplePage(unittest.TestCase):
    def page(self, built, at, area="", query=""):
        with tempfile.TemporaryDirectory() as d:
            health = [{"source": "synthetic", "url": "https://example.org/feed", "last_try": built,
                       "last_ok": built, "items": 5, "error": ""}]
            # Only the notices published by the build time, as on the real site.
            known = [n for n in notices() if n.published <= ist(built[:16])]
            gaz = places(known)
            page = build_site(build_events(known, gaz), gaz, d,
                              now=ist(built[:16]), health=health)
            out = subprocess.run(["node", str(HERE / "page_harness.js"), str(page), at, area, query],
                                 capture_output=True, text=True, check=True).stdout
            return json.loads(out)

    def test_fresh_page(self):
        r = self.page("2027-01-11T09:00:00+05:30", "2027-01-11T09:30:00+05:30")
        self.assertNotIn("stale", r["freshClass"])
        self.assertIn("Last successful check", r["fresh"])

    def test_stale_page_warns_and_does_not_say_no_cuts(self):
        r = self.page("2027-01-11T09:00:00+05:30", "2027-01-11T11:30:00+05:30", "bowenpally")
        self.assertIn("stale", r["freshClass"])
        self.assertIn("may be out of date", r["fresh"])
        self.assertIn("Can't confirm for Bowenpally", r["mine"])
        self.assertNotIn("No upcoming cuts for Bowenpally", r["mine"])

    def test_vague_name_is_not_auto_picked(self):
        r = self.page("2027-01-11T09:00:00+05:30", "2027-01-11T09:30:00+05:30", "", "nagar")
        self.assertIsNone(r["chosen"])
        self.assertIn("Several areas match", r["hint"])

    def test_exact_name_is_picked(self):
        r = self.page("2027-01-11T09:00:00+05:30", "2027-01-11T09:30:00+05:30", "", "gachibowli")
        self.assertEqual(r["chosen"], "gachibowli")
        self.assertIn("No water tomorrow in Gachibowli", r["mine"])
        self.assertIn("check this is your Gachibowli", r["mine"])

    def test_past_cut_never_claims_water_is_back(self):
        r = self.page("2027-01-20T09:00:00+05:30", "2027-01-20T09:30:00+05:30")
        self.assertIn("Scheduled window ended; restoration not confirmed.", r["recentShare"])
        self.assertNotIn("over now", r["recentShare"])
        self.assertNotIn("store water", r["recentShare"].lower())

    def test_new_area_can_be_picked_by_another_spelling(self):
        r = self.page("2027-01-19T10:00:00+05:30", "2027-01-19T10:30:00+05:30", "", "Kindi Basthi")
        self.assertEqual(r["chosen"], "kindi-basti")
        self.assertIn("No water tomorrow in Kindi Basti", r["mine"])

    def test_ecil_side_areas_can_be_picked(self):
        for q, want in [("Neredmet", "neredmet"), ("AS Rao Nagar", "a-s-rao-nagar"), ("ECIL", "ecil-x-roads")]:
            r = self.page("2027-01-11T09:00:00+05:30", "2027-01-11T09:30:00+05:30", "", q)
            self.assertEqual(r["chosen"], want, q)

    def test_day_only_says_times_not_given(self):
        r = self.page("2027-01-13T09:00:00+05:30", "2027-01-13T09:30:00+05:30")
        self.assertIn("times not given yet", r["upcoming"])


if __name__ == "__main__":
    unittest.main()

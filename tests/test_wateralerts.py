"""Tests against real past notices (saved in tests/fixtures on 30 Dec 2026).

Run from the project folder:  python -m unittest -v
"""

import glob
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from wateralerts.areas import find_area, fold, item_matches, load_gazetteer, similar
from wateralerts.events import build_events
from wateralerts.notify import due_alerts, heads_up_time, share_text
from wateralerts.parser import parse_item
from wateralerts.site import build_site
from wateralerts.sources import parse_feed
from wateralerts.store import Store
from wateralerts.timeutil import IST

FIX = Path(__file__).parent / "fixtures"
# The saved past notices are newspaper articles, so they stay out of the public
# repository. Without them these tests can't run.
if not (FIX / "articles.json").exists():
    raise unittest.SkipTest("tests/fixtures not present (kept out of the public repository)")


def ist(s):
    return datetime.fromisoformat(s).replace(tzinfo=IST)


def load_all():
    items = {}
    for f in sorted(glob.glob(str(FIX / "*.xml"))):
        source = Path(f).name.split("_")[0]  # e.g. siasat_hmwssb_feed_... -> siasat
        for it in parse_feed(Path(f).read_text(encoding="utf-8"), source):
            items.setdefault(it.url, it)
    notices = [parse_item(i.url, i.title, i.body, i.published, i.source) for i in items.values()]
    for a in json.loads((FIX / "articles.json").read_text(encoding="utf-8")):
        notices.append(parse_item(a["url"], a["title"], a["text"], datetime.fromisoformat(a["published"]), a["source"]))
    return notices


NOTICES = load_all()
BY_URL = {n.url: n for n in NOTICES}


def by_slug(slug):
    return next(n for u, n in BY_URL.items() if u.rstrip("/").endswith(slug))


class TestOtherPapers(unittest.TestCase):
    def test_siasat_day_only(self):
        n = by_slug("parts-of-hyderabad-face-10-hr-water-supply-disruption-on-dec-23-3605651")
        self.assertEqual(n.kind, "planned")
        self.assertEqual(n.confidence, "day")
        self.assertEqual(n.start.date(), ist("2026-12-23T00:00").date())
        self.assertEqual(n.hours, 10)
        self.assertEqual(len(n.areas), 30)

    def test_siasat_full_window(self):
        n = by_slug("hyderabad-water-supply-to-be-disrupted-for-24-hours-on-weekend-3582365")
        self.assertEqual((n.start, n.end), (ist("2026-11-21T21:00"), ist("2026-11-22T21:00")))


class TestFeeds(unittest.TestCase):
    def test_feed_has_full_text(self):
        items = parse_feed((FIX / "telanganatoday_hmwssb_feed_2026-12-30.xml").read_text(encoding="utf-8"), "tt")
        self.assertGreater(len(items), 300)
        self.assertTrue(all(i.published.tzinfo for i in items))
        self.assertGreater(sum(len(i.body) > 500 for i in items), 300)


class TestWindows(unittest.TestCase):
    """Start and end times read from real notices, checked by hand."""

    CASES = [
        # slug, start, end
        ("ten-hour-water-supply-shutdown-in-parts-of-hyderabad-on-wednesday", "2026-12-23T10:00", "2026-12-23T20:00"),
        ("water-supply-disruption-on-wednesday", "2026-12-23T10:00", "2026-12-23T20:00"),  # time in body, day only in title
        ("page-3-water-supply-disruption-on-wednesday", "2026-12-16T10:00", "2026-12-16T20:00"),
        ("parts-of-hyderabad-to-face-water-supply-disruption-on-dec-27-3608696", "2026-12-27T08:00", "2026-12-27T14:00"),
        ("hmwssb-announces-24-hour-water-supply-disruption-in-parts-of-hyderabad-2", "2026-11-21T21:00", "2026-11-22T21:00"),
        ("36-hour-water-supply-disruption-in-parts-of-hyderabad-from-nov-3", "2026-11-03T06:00", "2026-11-04T18:00"),
        ("water-supply-to-be-hit-in-parts-of-hyderabad-on-october-5-6", "2026-10-05T06:00", "2026-10-06T18:00"),
        ("water-supply-to-be-disrupted-for-24-hours-in-parts-of-hyderabad-3", "2026-08-17T10:00", "2026-08-18T10:00"),
        ("water-supply-to-be-disrupted-in-parts-of-hyderabad-on-august-5", "2026-08-05T10:00", "2026-08-05T16:00"),
        ("hyderabad-24-hour-water-supply-disruption-due-to-cleaning-at-asifnagar-filter-beds", "2026-05-02T06:00", "2026-05-03T06:00"),  # "for 24 hours from 6 am"
        ("water-supply-to-be-disrupted-in-several-parts-of-hyderabad-from-january-2-to-3", "2026-01-02T13:00", "2026-01-03T06:00"),  # "from Friday 1 pm to Saturday 6 am"
        ("no-water-supply-in-parts-of-hyderabad-for-18-hours-on-october-27", "2025-10-27T12:00", "2025-10-28T06:00"),  # "12 noon"
        ("48-hour-water-supply-disruption-in-hyderabad-from-september-9-hmwssb", "2025-09-09T06:00", "2025-09-10T11:00"),
        ("water-supply-to-be-disrupted-for-36-hours-from-december-27-in-parts-of-hyderabad", "2025-12-27T06:00", "2025-12-28T18:00"),
        ("hyderabad-to-face-36-hour-water-supply-disruption-from-january-10", "2026-01-10T06:00", "2026-01-11T18:00"),
    ]

    def test_windows(self):
        for slug, start, end in self.CASES:
            with self.subTest(slug):
                n = by_slug(slug)
                self.assertEqual(n.kind, "planned")
                self.assertEqual(n.start, ist(start))
                self.assertEqual(n.end, ist(end))
                self.assertEqual(n.confidence, "high")


class TestClassify(unittest.TestCase):
    def test_not_shutdowns(self):
        for slug in ["hyderabad-water-supply-unaffected-by-nagarjuna-sagar-shutdown-hmwssb",
                     "hmwssb-finishes-valve-work-ahead-of-schedule",
                     "pipeline-leak-disrupts-medak-water-supply",  # another town
                     "hmwssb-urges-cure-tankers-to-register",
                     "hyderabad-water-tanker-supplies-resume-after-hydraa-talks"]:
            with self.subTest(slug):
                self.assertNotIn(by_slug(slug).kind, ("planned", "postponed"))

    def test_postponement(self):
        self.assertEqual(by_slug("hmwssb-postpones-water-supply-disruption").kind, "postponed")

    def test_every_planned_notice_has_a_start(self):
        planned = [n for n in NOTICES if n.kind == "planned"]
        self.assertGreaterEqual(len(planned), 40)
        self.assertTrue(all(n.start for n in planned))


class TestAreas(unittest.TestCase):
    def test_extracted_lists(self):
        n = by_slug("ten-hour-water-supply-shutdown-in-parts-of-hyderabad-on-wednesday")
        self.assertEqual(len(n.areas), 30)
        self.assertIn("Gachibowli", n.areas)
        self.assertIn("Moulali", n.areas)
        n = by_slug("parts-of-hyderabad-to-face-water-supply-disruption-on-dec-27-3608696")
        self.assertIn("Rahmat Nagar", n.areas)
        self.assertIn("Sriram Nagar", n.areas)
        self.assertFalse(any(a.lower().startswith(("similarly", "while")) for a in n.areas))

    def test_every_planned_notice_lists_areas(self):
        for n in NOTICES:
            if n.kind == "planned":
                with self.subTest(n.url):
                    self.assertTrue(n.areas)

    def test_spelling_variants_fold_together(self):
        groups = [["Tattikhana", "Thattikhana", "Tatti Khana", "Tatikana"],
                  ["Auto Nagar", "Autonagar"], ["S.R. Nagar", "SR Nagar", "S R Nagar"],
                  ["Peerzadiguda", "Peerjadiguda"], ["Hasmathpet", "Hashmatpet"],
                  ["No. 9", "Number 9", "9 Number"], ["Gauthamnagar", "Gouthamnagar"]]
        for g in groups:
            with self.subTest(g):
                self.assertEqual(len({fold(x) for x in g}), 1)

    def test_different_places_stay_apart(self):
        for a, b in [("Vinay Nagar", "Vinayak Nagar"), ("Balanagar", "Balaji Nagar"),
                     ("Hindi Nagar", "Indira Nagar"), ("Ashok Nagar", "Asif Nagar"),
                     ("Banjara Hills", "Banjara Nagar"), ("Vaishnavi Nagar", "Vasavi Nagar")]:
            with self.subTest((a, b)):
                self.assertFalse(similar(fold(a), fold(b)))

    def test_item_inside_longer_text(self):
        self.assertTrue(item_matches("parts of Madhapur", {fold("Madhapur")}))
        self.assertTrue(item_matches("Saibaba Nagar and Radhika sections", {fold("Saibaba Nagar")}))
        self.assertFalse(item_matches("Banjara Nagar", {fold("Banjara Hills")}))

    def test_find_area(self):
        self.assertEqual(find_area("gachibowly")[0]["name"], "Gachibowli")
        self.assertEqual(find_area("sr nagar")[0]["name"], "SR Nagar")
        self.assertEqual(find_area("Thattikhana")[0]["name"], "Tattikhana")


class TestEvents(unittest.TestCase):
    def setUp(self):
        self.events = build_events(NOTICES, load_gazetteer())

    def find(self, start):
        return [e for e in self.events if e.start == ist(start)]

    def test_two_reports_one_event(self):
        ev = self.find("2026-12-23T10:00")
        self.assertEqual(len(ev), 1)
        # Two Telangana Today stories, Siasat's (which gives only the day) and The Hans India's.
        self.assertEqual(sorted(x["source"] for x in ev[0].sources),
                         ["siasat", "telanganatoday", "telanganatoday", "thehansindia"])
        self.assertEqual(ev[0].confidence, "high")
        self.assertEqual(ev[0].end, ist("2026-12-23T20:00"))
        self.assertIn("gachibowli", ev[0].area_ids)
        self.assertIn("tattikhana", ev[0].area_ids)  # notices spell it Tattikhana and Thattikhana

    def test_same_article_two_addresses(self):
        ev = self.find("2026-12-27T08:00")
        self.assertEqual(len(ev), 1)
        self.assertEqual(len(ev[0].sources), 1)  # siasat.com/... and www.siasat.com/.../

    def test_postponed(self):
        ev = self.find("2026-12-16T10:00")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0].status, "postponed")
        self.assertEqual(self.find("2026-12-23T10:00")[0].status, "scheduled")


class TestAlerts(unittest.TestCase):
    def setUp(self):
        self.event = next(e for e in build_events(NOTICES, load_gazetteer()) if e.start == ist("2026-12-23T10:00"))
        self.subs = [{"id": "a", "area_id": "gachibowli"}, {"id": "b", "area_id": "kukatpally"}]
        self.sent = set()

    def due(self, now):
        return [(s["id"], k) for s, e, k in
                due_alerts([self.event], self.subs, lambda s, e, k: (s, e, k) in self.sent, ist(now))]

    def test_heads_up_evening_before(self):
        self.assertEqual(heads_up_time(self.event), ist("2026-12-22T19:00"))
        self.assertEqual(self.due("2026-12-22T18:00"), [])
        self.assertEqual(self.due("2026-12-22T19:05"), [("a", "heads_up")])  # Kukatpally isn't affected
        self.sent.add(("a", self.event.id, "heads_up"))
        self.assertEqual(self.due("2026-12-22T21:00"), [])

    def test_postponed_follow_up(self):
        self.sent.add(("a", self.event.id, "heads_up"))
        self.event.status = "postponed"
        self.assertEqual(self.due("2026-12-22T21:00"), [("a", "postponed")])

    def test_day_only_wording(self):
        from wateralerts.events import Event
        from wateralerts.notify import window_text
        e = Event("x", ist("2026-12-23T00:00"), None, ["Gachibowli"], "", confidence="day", duration=10,
                  sources=[{"url": "u", "title": "t", "source": "siasat", "published": "2026-12-21T20:08:00+05:30"}])
        self.assertEqual(window_text(e), "Wed 23 Dec for 10 hours, times not given yet")
        self.assertEqual(e.ends, ist("2026-12-24T00:00"))

    def test_share_text(self):
        t = share_text(self.event, "Gachibowli")
        self.assertIn("No water supply in Gachibowli", t)
        self.assertIn("Wed 23 Dec, 10 AM to 8 PM (10 hours)", t)
        self.assertIn("https://telanganatoday.com/", t)


class TestStore(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(Path(d) / "t.db")
            self.assertTrue(s.add_item("u1", "tt", "t", ist("2026-12-21T18:53"), "body"))
            self.assertFalse(s.add_item("u1", "tt", "t", ist("2026-12-21T18:53"), "body"))
            self.assertEqual(len(list(s.items())), 1)
            s.subscribe("web:1", "console", "me", "gachibowli")
            s.mark_sent("web:1", "e1", "heads_up")
            self.assertTrue(s.was_sent("web:1", "e1", "heads_up"))
            s.close()


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestPage(unittest.TestCase):
    def run_page(self, now, area):
        with tempfile.TemporaryDirectory() as d:
            events = build_events(NOTICES, load_gazetteer())
            page = build_site(events, load_gazetteer(), d, now=ist(now[:16]))
            out = subprocess.run(["node", str(Path(__file__).parent / "page_harness.js"), str(page), now, area],
                                 capture_output=True, text=True, check=True).stdout
            return json.loads(out)

    def test_evening_before(self):
        r = self.run_page("2026-12-22T20:00:00+05:30", "gachibowli")
        self.assertIn("No water tomorrow in Gachibowli, 10 AM to 8 PM. Store water tonight.", r["mine"])
        self.assertIn("No water supply in Gachibowli", r["share"])
        self.assertNotIn("27 Dec", r["upcoming"])  # announced on 26 Dec, unknown on 22 Dec
        self.assertIn("Postponed", r["recent"])

    def test_recent_share_is_past_tense(self):
        r = self.run_page("2026-12-30T12:00:00+05:30", "gachibowli")
        self.assertTrue(r["recentButton"])
        self.assertRegex(r["recentShare"], r"^Update: a water cut in .+ was scheduled for Sun, 27 Dec, 8 AM to 2 PM")
        self.assertIn("Scheduled window ended; restoration not confirmed.", r["recentShare"])
        self.assertNotIn("over now", r["recentShare"])
        self.assertNotIn("store water", r["recentShare"].lower())

    def test_area_not_affected(self):
        r = self.run_page("2026-12-22T20:00:00+05:30", "kukatpally")
        self.assertIn("No upcoming cuts for Kukatpally in the notices so far", r["mine"])

    def test_js_fold_matches_python(self):
        r = self.run_page("2026-12-22T20:00:00+05:30", "")
        self.assertEqual(r["fold"], [fold(x) for x in ["Tatti Khana", "Thattikhana", "S.R. Nagar", "Peerjadiguda"]])


if __name__ == "__main__":
    unittest.main()

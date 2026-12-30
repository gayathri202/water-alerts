# Hyderabad water cut alerts

A web page where anyone picks their area and sees upcoming water supply
shutdowns there, with a one-tap WhatsApp message that apartment and colony
group admins can forward.

Behind it: a watcher that reads the news feeds carrying the water board's
(HMWSSB) shutdown notices, a parser that turns each notice into a date, a time
window, a list of areas and a reason, and an area matcher that copes with the
many spellings of each locality.

Live page: https://gayathri202.github.io/water-alerts/

Python 3.10+ and the standard library only. Nothing to install.

## Try it

```
python -m wateralerts check --out site     # fetch the feeds, store new items, write site/index.html
python -m wateralerts show                 # list shutdowns found
python -m wateralerts area "thattikhana"   # look up an area
python -m wateralerts build --out site-demo --now 2026-12-22T20:00   # a demo page frozen at that time
python -m wateralerts run                  # check every 30 minutes
```

Tests (23, against real past notices; the page tests need Node):

```
python -m unittest discover -s tests -t .
```

The saved past notices the tests use are newspaper articles, so they are kept
out of this repository and the tests skip without them. Save feed files into
`tests/fixtures/` and run `python -m wateralerts import tests/fixtures/*.xml`
to work with history locally.

## Where the notices come from

Checked on 30 Dec 2026:

| Source | What it gives | Read by the watcher? |
|---|---|---|
| HMWSSB on X (@HMWSSBOnline) | First place notices appear | No: X needs a paid API to read |
| hyderabadwater.gov.in | No notice list found; the site refused automated visits | No |
| Telangana Today (`/tag/hmwssb`, `/tag/hyderabad-water-supply`, `/tag/drinking-water-supply` feeds) | Full press-release text, usually the same afternoon, back to 2020 | Yes |
| Siasat (`/tag/hmwssb/feed`, `/news/hyderabad/feed`) | Full text; caught the 27 Dec 2026 Borabanda cut that Telangana Today missed | Yes |
| The Hans India (Hyderabad feed) | Full text, but the feed holds about a day | Yes |
| The New Indian Express (Hyderabad feed) | Full text, about five days | Yes |
| The Hindu, Deccan Chronicle | Feeds carry only a summary; article pages refused automated reading | No |

When several papers report the same cut, the page shows it once and links
every report. Some reports give only the day ("a 10-hour disruption on
Wednesday"); the page says the times weren't given until another report has them.

Notices usually come 1 to 3 days ahead, but some come the same day (a 2 Jan
2026 repair was announced at noon for 1 PM). The board sometimes postpones a
cut (16 Dec 2026), and the page marks those.

## How it works

- `wateralerts/sources.py`: the feed list and an RSS reader.
- `wateralerts/parser.py`: decides whether an item is a planned cut, an
  ongoing one, a postponement or unrelated, then reads the window
  ("from 6 am on November 3 to 6 pm on November 4", "from Friday 1 pm to
  Saturday 6 am", "for 24 hours from 6 am on May 2", "from 10 am to 8 pm"
  with the day only in the headline) and the area list.
- `wateralerts/areas.py` and `data/areas.json`: 425 localities collected from
  past notices, with spellings grouped (Tattikhana / Thattikhana / Tatti Khana /
  Tatikana). Add spellings the grouping misses to `data/aliases_manual.json`,
  then run `python tools/build_gazetteer.py`.
- `wateralerts/events.py`: joins reports of the same cut and applies postponements.
- `wateralerts/site.py` and `wateralerts/page.html`: the web page, one HTML
  file with the data inside, so any static host works. Its Map tab loads
  Leaflet and OpenStreetMap tiles only when opened.
- `tools/geocode.py` and `data/coords.json`: map positions for the areas,
  looked up once from OpenStreetMap's Nominatim (one request a second, results
  kept). Names that only match a street or a shop are left off the map. The
  "Find map positions for areas" workflow runs it by hand or monthly.
- `wateralerts/notify.py`: the message wording, and a pluggable push layer
  (heads-up at 7 PM the evening before, follow-up if postponed) for when
  WhatsApp or another channel is added.

On the 41 planned cuts in the saved feeds (2021 to 2026), every one got a
start time and an area list; the 15 checked by hand are in the tests.

## How the live page updates

`.github/workflows/update.yml` runs every 30 minutes (and on each push): it
reads the feeds, rebuilds the page with `--page-url` so every WhatsApp message
links back, and publishes `site/` to GitHub Pages. The notice history is kept
in a workflow cache, not in the repository.

## Known limits

- Some locality names exist in more than one part of the city (Saibaba Nagar,
  Adarsh Nagar, Vinayak Nagar). The page matches by name, so a person may see a
  cut for the other one. Notices rarely name the zone.
- Only Telangana Today is read today. If it misses a notice, the page does too.
- Times are as the board announced them; supply often takes hours more to return.
- Not an official HMWSSB service, and the page says so.

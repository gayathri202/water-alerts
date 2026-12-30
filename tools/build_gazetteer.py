"""Rebuild data/areas.json from past notices.

Run from the project folder:  python tools/build_gazetteer.py [feed.xml ...]
With no arguments it reads the saved feeds and articles in tests/fixtures.
"""

import glob
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wateralerts.areas import build_gazetteer  # noqa: E402
from wateralerts.parser import parse_item  # noqa: E402
from wateralerts.sources import parse_feed  # noqa: E402

NOT_A_PLACE = re.compile(
    r"reservoir|command|connections?|off-?take|points|industrial area|railway area|bulk|"
    r"consumers|several|^some |^other|^nearby|\bwards?\b|^areas?\b|^division|^under |^where |^include",
    re.I,
)


def main(paths):
    feeds = paths or sorted(glob.glob(str(ROOT / "tests/fixtures/*.xml")))
    notices = []
    for f in feeds:
        for it in parse_feed(Path(f).read_text(encoding="utf-8"), "feed"):
            notices.append(parse_item(it.url, it.title, it.body, it.published, it.source))
    arts = ROOT / "tests/fixtures/articles.json"
    if not paths and arts.exists():
        for a in json.loads(arts.read_text(encoding="utf-8")):
            notices.append(parse_item(a["url"], a["title"], a["text"], datetime.fromisoformat(a["published"]), a["source"]))
    names = [a for n in notices if n.kind in ("planned", "ongoing", "postponed") for a in n.areas
             if not NOT_A_PLACE.search(a)]
    manual = json.loads((ROOT / "data/aliases_manual.json").read_text(encoding="utf-8"))
    manual.pop("_note", None)
    gaz = build_gazetteer(names, manual)
    out = ROOT / "data/areas.json"
    out.write_text(json.dumps(gaz, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(gaz)} places from {len(names)} mentions in {len(notices)} items -> {out}")


if __name__ == "__main__":
    main(sys.argv[1:])

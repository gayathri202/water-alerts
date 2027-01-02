"""Match a person's area against the localities named in a notice.

Notices spell the same place many ways: "Auto Nagar" / "Autonagar",
"Tattikhana" / "Thattikhana" / "Tatti Khana" / "Tatikana",
"Peerzadiguda" / "Peerjadiguda", "S.R. Nagar" / "SR Nagar" / "S R Nagar".
``fold`` maps all of these to one key; ``matches`` also allows a near-miss
(fuzzy ratio) and a match inside a longer item ("parts of Madhapur",
"Saibaba Nagar and Radhika sections").

The gazetteer (data/areas.json) groups spellings seen in past notices under
one name, so the web page can offer a pick list.
"""

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

GAZETTEER_PATH = Path(__file__).resolve().parent.parent / "data" / "areas.json"

# Applied in order to the squashed lowercase name.
_FOLDS = [
    ("ph", "f"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("kh", "k"), ("gh", "g"),
    ("sh", "s"), ("ch", "c"), ("z", "j"), ("w", "v"), ("q", "k"), ("x", "ks"),
    ("ee", "i"), ("oo", "u"), ("y", "i"), ("au", "o"), ("ou", "o"),
]
# Common endings. Two names that differ only before the same ending must be
# compared on the part before it, or "Vinay Nagar" looks like "Vinayak Nagar".
_SUFFIXES = ["nagar", "guda", "gudem", "pet", "pali", "puram", "puri", "coloni", "hils",
             "bad", "basti", "banda", "kunta", "gir", "mandi", "bag"]
_NUM_WORDS = {"no": "number", "num": "number"}


def words(name: str) -> list[str]:
    s = name.lower().replace("&", " and ")
    s = re.sub(r"(?<=\b[a-z])\.(?=[a-z]\b)", "", s)  # S.R. -> sr
    s = re.sub(r"['’`.]", "", s)
    ws = re.findall(r"[a-z0-9]+", s)
    return [_NUM_WORDS.get(w, w) for w in ws]


def fold_word(w: str) -> str:
    for a, b in _FOLDS:
        w = w.replace(a, b)
    if w:
        w = w[0] + w[1:].replace("h", "")  # keep a leading h: Hindi Nagar is not Indira Nagar
    return re.sub(r"(.)\1+", r"\1", w)


def fold(name: str) -> str:
    """One key for all common spellings of a name."""
    ws = words(name)
    # "9 Number" / "Number 9" / "No. 9" -> same key
    if "number" in ws and any(w.isdigit() for w in ws):
        ws = sorted(ws)
    return fold_word("".join(ws))


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def similar(a_key: str, b_key: str, threshold: float = 0.88) -> bool:
    """Same place? Exact folded match, or a near miss on the distinctive part."""
    if a_key == b_key:
        return True
    for suf in _SUFFIXES:
        if a_key.endswith(suf) and b_key.endswith(suf):
            a_key, b_key = a_key[: -len(suf)], b_key[: -len(suf)]
            if a_key and a_key == b_key:
                return True
            break
    if min(len(a_key), len(b_key)) < 5 or a_key[0] != b_key[0]:
        return False
    return _ratio(a_key, b_key) >= threshold


def _spans(item: str) -> set[str]:
    """Folded keys for every run of up to 5 consecutive words in the item."""
    ws = words(item)
    return {fold_word("".join(ws[i:j])) for i in range(len(ws)) for j in range(i + 1, min(len(ws), i + 5) + 1)}


def _spans_match(spans: set[str], keys: set[str]) -> bool:
    if spans & keys:
        return True
    for span in spans:
        for k in keys:
            if abs(len(span) - len(k)) <= 3 and span[:1] == k[:1] and similar(span, k):
                return True
    return False


def item_matches(item: str, alias_keys: set[str]) -> bool:
    """Does one notice item (e.g. 'parts of Madhapur') name one of these places?"""
    return _spans_match(_spans(item), alias_keys)


# --- Gazetteer ------------------------------------------------------------

EXTRA_PATH = Path(__file__).resolve().parent.parent / "data" / "places_extra.json"


@lru_cache(maxsize=2)
def load_gazetteer(path: str = str(GAZETTEER_PATH), extra: bool = True) -> list[dict]:
    """[{"id": "gachibowli", "name": "Gachibowli", "aliases": [...]}, ...]

    With ``extra``, localities from data/places_extra.json that the notices
    haven't named yet are added too, so people can search for them."""
    p = Path(path)
    if not p.exists():
        return []
    gaz = json.loads(p.read_text(encoding="utf-8"))
    if extra and EXTRA_PATH.exists():
        gaz = add_places(gaz, json.loads(EXTRA_PATH.read_text(encoding="utf-8")).get("places", []))
    return gaz


def add_places(gazetteer: list[dict], places: list[dict]) -> list[dict]:
    """Add places (name and aliases) that aren't already in the list under any spelling."""
    out = list(gazetteer)
    known = set().union(*(alias_keys(e) for e in out)) if out else set()
    taken = {e["id"] for e in out}
    for pl in places:
        names = [pl["name"], *pl.get("aliases", [])]
        keys = {fold(x) for x in names}
        if keys & known or notice_area_ids([pl["name"]], out):
            continue
        base = re.sub(r"[^a-z0-9]+", "-", pl["name"].lower()).strip("-") or "place"
        pid, i = base, 2
        while pid in taken:
            pid, i = f"{base}-{i}", i + 1
        taken.add(pid)
        known |= keys
        out.append({"id": pid, "name": pl["name"], "aliases": list(pl.get("aliases", [])), "seen": 0, "extra": True})
    return out


NOT_A_PLACE = re.compile(
    r"reservoir|command|connections?|off-?take|points|industrial area|railway area|bulk|"
    r"consumers|several|^some |^other|^nearby|\bwards?\b|^areas?\b|^division|^under |^where |^include",
    re.I,
)


def extend_gazetteer(gazetteer: list[dict], names: list[str]) -> list[dict]:
    """Add the area names that new notices use and the saved list doesn't know yet,
    so a colony named for the first time can be searched and matched at once.
    Returns a new list; the saved list is left as it is."""
    out = list(gazetteer)
    taken = {e["id"] for e in out}
    known = set().union(*(alias_keys(e) for e in out)) if out else set()
    for n in names:
        n = re.sub(r"\s+", " ", n).strip(" .,-")
        if not (2 < len(n) <= 40 and re.search(r"[A-Za-z]{3}", n)) or NOT_A_PLACE.search(n):
            continue
        if not n[0].isupper() or len(n.split()) > 5:
            continue
        if fold(n) in known or notice_area_ids([n], out):
            continue
        known.add(fold(n))
        base = re.sub(r"[^a-z0-9]+", "-", n.lower()).strip("-") or "place"
        pid, i = base, 2
        while pid in taken:
            pid, i = f"{base}-{i}", i + 1
        taken.add(pid)
        out.append({"id": pid, "name": n, "aliases": [], "seen": 1, "auto": True})
    return out


def alias_keys(entry: dict) -> set[str]:
    keys = entry.get("_keys")
    if keys is None:
        keys = entry["_keys"] = {fold(a) for a in [entry["name"], *entry.get("aliases", [])]}
    return keys


def find_area(query: str, gazetteer: list[dict] | None = None) -> list[dict]:
    """Best gazetteer entries for what someone typed, best first (max 5)."""
    gazetteer = load_gazetteer() if gazetteer is None else gazetteer
    q = fold(query)
    if not q:
        return []
    scored = []
    for e in gazetteer:
        keys = alias_keys(e)
        if q in keys:
            scored.append((2.0, e))
            continue
        best = max(_ratio(q, k) for k in keys)
        if any(k.startswith(q) for k in keys) and len(q) >= 3:
            best = max(best, 0.95)
        if best >= 0.75:
            scored.append((best, e))
    scored.sort(key=lambda x: (-x[0], x[1]["name"]))
    return [e for _, e in scored[:5]]


def notice_area_ids(areas: list[str], gazetteer: list[dict] | None = None) -> list[str]:
    """Which gazetteer places does this list of notice items cover?"""
    gazetteer = load_gazetteer() if gazetteer is None else gazetteer
    spans = set().union(*(_spans(a) for a in areas)) if areas else set()
    firsts = {sp[:1] for sp in spans}
    # Localities added ahead of any notice match only a whole item, so "Koti"
    # doesn't match "Alauddin Koti" and "Secunderabad" doesn't match the Cantonment.
    whole = {fold(re.sub(r"\([^)]*\)", " ", a)) for a in areas}
    ids = []
    for e in gazetteer:
        keys = alias_keys(e)
        if e.get("extra"):
            if keys & whole:
                ids.append(e["id"])
            continue
        if not any(k[:1] in firsts for k in keys):
            continue
        if _spans_match(spans, keys):
            ids.append(e["id"])
    return ids


def build_gazetteer(names: list[str], manual: dict[str, list[str]] | None = None) -> list[dict]:
    """Group spellings into places. ``names`` may repeat; the commonest spelling wins."""
    counts: dict[str, int] = {}
    for n in names:
        n = re.sub(r"\s+", " ", n).strip()
        if 2 < len(n) <= 40 and re.search(r"[A-Za-z]{3}", n):
            counts[n] = counts.get(n, 0) + 1
    clusters: list[dict] = []
    # Manual groups first, so known variant sets stay together.
    for name, aliases in (manual or {}).items():
        clusters.append({"name": name, "names": {name: 10**6, **{a: 0 for a in aliases}},
                         "keys": {fold(x) for x in [name, *aliases]}})
    for n, c in sorted(counts.items(), key=lambda x: -x[1]):
        k = fold(n)
        home = next((cl for cl in clusters if any(similar(k, ck, 0.9) for ck in cl["keys"])), None)
        if home is None:
            clusters.append({"name": n, "names": {n: c}, "keys": {k}})
        else:
            home["names"][n] = home["names"].get(n, 0) + c
            home["keys"].add(k)
    out = []
    used = set()
    for cl in clusters:
        name = max(cl["names"].items(), key=lambda x: x[1])[0]
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        i, slug = 2, base
        while slug in used:
            slug, i = f"{base}-{i}", i + 1
        used.add(slug)
        aliases = sorted(a for a in cl["names"] if a != name)
        seen_count = sum(cl["names"].values()) - (10**6 if name in (manual or {}) else 0)
        out.append({"id": slug, "name": name, "aliases": aliases, "seen": max(seen_count, 0)})
    out.sort(key=lambda e: e["name"].lower())
    return out

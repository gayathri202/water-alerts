"""Turn a news item about HMWSSB into a structured shutdown notice.

Rule-based on purpose: notices follow a handful of stock phrasings
("from 6 am on November 3 to 6 pm on November 4", "from 10 am to 8 pm",
"for 24 hours from 6 am on May 2", "from Friday 1 pm to Saturday 6 am"),
so regular expressions cover them and stay testable. Anything the rules
can't place gets ``start=None`` and should be reviewed by a person.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from typing import Optional

from .timeutil import IST, to_ist

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

_MON = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_WD = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"

TIME_RE = re.compile(
    r"\b(?:(?P<h>\d{1,2})(?:[.:](?P<m>\d{2}))?\s*(?P<ap>a\.?\s?m\b\.?|p\.?\s?m\b\.?)|(?P<noon>12\s*noon|noon)|(?P<midnight>midnight))",
    re.I,
)
DATE_RE = re.compile(
    rf"\b(?:(?P<mon1>{_MON})\s+(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s*(?P<y1>20\d\d))?"
    rf"|(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<mon2>{_MON})(?:,?\s*(?P<y2>20\d\d))?"
    rf"|(?P<d3>\d{{1,2}})[./-](?P<m3>\d{{1,2}})[./-](?P<y3>20\d\d))",
    re.I,
)
WEEKDAY_RE = re.compile(rf"\b(?P<wd>{_WD})\b", re.I)
DURATION_RE = re.compile(r"\b(?P<n>\d{1,3})[-\s]?(?:hours?|hrs?)\b", re.I)
WORD_DURATION = {"six": 6, "ten": 10, "twelve": 12, "eighteen": 18, "twenty-four": 24}
WORD_DURATION_RE = re.compile(r"\b(?P<w>six|ten|twelve|eighteen|twenty-four)[-\s]hours?\b", re.I)

# --- What kind of item is this? -------------------------------------------

SUPPLY = re.compile(
    r"water supply|drinking water|supply (?:will|would) be|no water|supply of water",
    re.I,
)
CUT = re.compile(
    r"disrupt|shut\s?-?down|interrupt|suspend|no (?:drinking )?water supply|water cut|supply cut"
    r"|halted|be hit|be stopped|low[- ]pressure|be affected",
    re.I,
)
POSTPONED = re.compile(r"postpone|deferred|called off|has been cancelled|stands cancelled", re.I)
NOT_A_CUT = re.compile(
    r"unaffected|uninterrupted|remain normal|no disruption|restores? (?:drinking )?water"
    r"|restored|completes?|finishes|ahead of schedule|online services",
    re.I,
)
# Datelines for other towns: a Medak or Warangal story is not ours.
OTHER_TOWN = re.compile(
    r"^\s*(?:medak|warangal|siddipet|sangareddy|karimnagar|khammam|nizamabad|nalgonda"
    r"|adilabad|mahabubnagar|kumram bheem asifabad|asifabad|vikarabad|jagtial|mancherial"
    r"|suryapet|kamareddy|peddapalli|bhupalpally|mulugu|wanaparthy|nagarkurnool)\b",
    re.I,
)


@dataclass
class Notice:
    url: str
    title: str
    source: str
    published: Optional[datetime]
    kind: str  # "planned" | "postponed" | "ongoing" | "other"
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    areas: list[str] = field(default_factory=list)
    areas_text: str = ""
    reason: str = ""
    confidence: str = "low"  # "high": full window read; "day": only the day was given; "low": unsure
    duration: Optional[float] = None  # hours, when the notice says "10-hour" but gives no times
    text: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("published", "start", "end"):
            d[k] = d[k].isoformat() if d[k] else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Notice":
        d = dict(d)
        for k in ("published", "start", "end"):
            d[k] = datetime.fromisoformat(d[k]) if d.get(k) else None
        return cls(**d)

    @property
    def hours(self) -> Optional[float]:
        if self.start and self.end:
            return (self.end - self.start).total_seconds() / 3600
        return self.duration


# --- Text cleanup -----------------------------------------------------------

def clean_text(raw: str) -> str:
    """HTML or markdown body -> plain text paragraphs."""
    t = html.unescape(raw or "")
    t = re.sub(r"<(script|style|figure|iframe)[^>]*>.*?</\1>", " ", t, flags=re.S | re.I)
    t = re.sub(r"</p>|<br\s*/?>|</h\d>|</li>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)  # markdown links
    t = t.replace("**", "")
    # Drop the feed's boilerplate tail.
    t = re.split(r"Now you can get handpicked stories|Join Our Whatsapp|Follow Us :|Get the latest updates in Hyderabad"
                 r"|Also Read:|Click here to|\n\s*Correction:", t)[0]
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"[ \t\u00a0]+", " ", t)
    t = re.sub(r"\s*\n\s*", "\n", t)
    return t.strip()


# --- Classification ---------------------------------------------------------

def classify(title: str, text: str) -> str:
    head = f"{title}\n{text[:600]}"
    if OTHER_TOWN.match(text or "") and "hyderabad" not in title.lower():
        return "other"
    if not SUPPLY.search(head) and "water" not in title.lower():
        return "other"
    if POSTPONED.search(head) and (CUT.search(title) or re.search(r"postpone\w*[^.]{0,80}(?:disrupt|shut|interrupt|suspen)|(?:disrupt|shut|interrupt|suspen)\w*[^.]{0,80}postpone", head, re.I)):
        return "postponed"
    if NOT_A_CUT.search(title) and not re.search(r"\bto be\b|\bwill\b", title, re.I):
        return "other"
    if not CUT.search(head):
        return "other"
    # Planned: something "will"/"to be" disrupted, with a time or a date ahead.
    future = re.search(
        r"\bwill\b|\bto be\b|\bto face\b|\bscheduled\b|\bproposed\b|\bto suspend\b"
        r"|\bannounces?\b|\bto take up\b|\bthere will be\b|\bfrom \d",
        head, re.I,
    )
    cut_near_supply = re.search(
        r"supply[^.]{0,60}?(?:disrupt|interrupt|suspen|shut|halt|be affected|be hit)"
        r"|(?:disrupt|interrupt|suspen|shut|halt)\w*[^.]{0,40}?supply|no (?:drinking )?water", head, re.I)
    if future and (TIME_RE.search(text) or DATE_RE.search(head)) and (CUT.search(title) or cut_near_supply):
        return "planned"
    return "ongoing" if CUT.search(title) else "other"


# --- Dates and times --------------------------------------------------------

@dataclass
class _Tok:
    kind: str  # time | date | weekday
    start: int
    end: int
    value: object


def _time_value(m: re.Match) -> tuple[int, int]:
    if m.group("noon"):
        return 12, 0
    if m.group("midnight"):
        return 0, 0
    h = int(m.group("h"))
    mi = int(m.group("m") or 0)
    pm = m.group("ap").lower().startswith("p")
    if h == 12:
        h = 12 if pm else 0
    elif pm:
        h += 12
    return h, mi


def _date_value(m: re.Match) -> tuple[Optional[int], int, int]:
    if m.group("mon1"):
        return (int(m.group("y1")) if m.group("y1") else None,
                MONTHS[m.group("mon1").lower().rstrip(".")], int(m.group("d1")))
    if m.group("mon2"):
        return (int(m.group("y2")) if m.group("y2") else None,
                MONTHS[m.group("mon2").lower().rstrip(".")], int(m.group("d2")))
    return int(m.group("y3")), int(m.group("m3")), int(m.group("d3"))


def _tokens(text: str) -> list[_Tok]:
    toks: list[_Tok] = []
    for m in TIME_RE.finditer(text):
        toks.append(_Tok("time", m.start(), m.end(), _time_value(m)))
    for m in DATE_RE.finditer(text):
        try:
            v = _date_value(m)
        except KeyError:
            continue
        if 1 <= v[1] <= 12 and 1 <= v[2] <= 31:
            toks.append(_Tok("date", m.start(), m.end(), v))
    for m in WEEKDAY_RE.finditer(text):
        toks.append(_Tok("weekday", m.start(), m.end(), WEEKDAYS[m.group("wd").lower()]))
    toks.sort(key=lambda t: t.start)
    # A "6.00" inside a date like 29.08.2026 is not a time; drop overlaps.
    out: list[_Tok] = []
    for t in toks:
        if out and t.start < out[-1].end:
            if t.kind == "date" and out[-1].kind == "time":
                out[-1] = t
            continue
        out.append(t)
    return out


def _resolve_date(tok: _Tok, published: datetime) -> datetime:
    """Turn a date or weekday token into a calendar day near the publish date."""
    pub = to_ist(published)
    base = pub.replace(hour=0, minute=0, second=0, microsecond=0)
    if tok.kind == "weekday":
        delta = (tok.value - base.weekday()) % 7
        return base + timedelta(days=delta)
    year, month, day = tok.value
    if year is None:
        year = pub.year
        cand = datetime(year, month, day, tzinfo=IST)
        if cand < base - timedelta(days=60):  # Dec story about a Jan date
            cand = datetime(year + 1, month, day, tzinfo=IST)
        return cand
    return datetime(year, month, day, tzinfo=IST)


def _nearest_day(toks: list[_Tok], lo: int, hi: int, last: bool = False) -> Optional[_Tok]:
    found = [t for t in toks if lo <= t.start < hi and t.kind in ("date", "weekday")]
    if not found:
        return None
    return found[-1] if last else found[0]


def _day_after(toks, text, t, slack: int = 0) -> Optional[_Tok]:
    """A day written right after a time: '6 am on November 3', '1 pm on Friday (January 2)'."""
    for d in toks:
        if d.kind in ("date", "weekday") and d.start >= t.end:
            gap = text[t.end:d.start]
            if re.fullmatch(r"[\s,]*(?:on|of)?[\s,(]*", gap, re.I) or (slack and len(gap) <= slack and "." not in gap):
                return d
            return None
    return None


def _day_before(toks, text, t) -> Optional[_Tok]:
    """A day written right before a time: 'from Friday 1 pm', 'to Saturday 6 am'."""
    prev = [d for d in toks if d.kind in ("date", "weekday") and d.end <= t.start]
    if prev:
        d = prev[-1]
        if re.fullmatch(r"[\s,]*(?:from|at)?[\s,]*", text[d.end:t.start], re.I):
            return d
    return None


def _window_in(text: str, published: datetime, default_day: Optional[_Tok] = None):
    """Find (start, end, high_confidence) in one block of text."""
    toks = _tokens(text)
    times = [t for t in toks if t.kind == "time"]
    for i, t1 in enumerate(times):
        lead = text[max(0, t1.start - 25):t1.start].lower()
        if not re.search(r"\b(from|between|since|at)\b[^.]*$", lead) and not re.search(r"\bfrom\s+" + _WD + r"\s*$", lead, re.I):
            continue
        t2 = times[i + 1] if i + 1 < len(times) else None
        if t2 is not None:
            gap = text[t1.end:t2.start]
            if len(gap) > 90 or not re.search(r"\b(to|till|until|up ?to|and)\b|[-–]", gap, re.I):
                t2 = None
        # Which day does each time belong to?
        sent_start = max(text.rfind(". ", 0, t1.start), text.rfind("\n", 0, t1.start)) + 1
        d1 = (_day_after(toks, text, t1)            # "6 am on November 3"
              or _day_before(toks, text, t1)        # "from Friday 1 pm"
              or _nearest_day(toks, sent_start, t1.start, last=True)  # "On August 5, from 10 am"
              or (_day_after(toks, text, t2, slack=25) if t2 else None)  # "10 am to 8 pm on Dec 23"
              or default_day)
        d2 = None
        if t2 is not None:
            d2 = _day_after(toks, text, t2) or _day_before(toks, text, t2)
            if d2 is not None and d1 is not None and d2.start == d1.start:
                d2 = None
        if d1 is None:
            continue
        day1 = _resolve_date(d1, published)
        h, m = t1.value
        start = day1.replace(hour=h, minute=m)
        end = None
        if t2 is not None:
            day2 = _resolve_date(d2, published) if d2 is not None else day1
            if d2 is not None and d2.kind == "weekday" and day2 < day1:
                day2 += timedelta(days=7)
            h2, m2 = t2.value
            end = day2.replace(hour=h2, minute=m2)
            if end <= start:
                end += timedelta(days=1)
        return start, end, t2 is not None
    return None


def _day_only(title: str, text: str, published: datetime):
    """No clock times given ("a 10-hour disruption on Wednesday, December 23"):
    keep the day, mark the confidence "day" so the page says the time wasn't given."""
    cut = r"(?:disrupt|shut\s?-?down|interrupt|suspen|cut|halt|hit|affect)\w*"
    if not re.search(rf"(?:water|supply)[^.]{{0,40}}\b{cut}|\b{cut}[^.]{{0,25}}(?:water|supply)", title, re.I) \
            or re.search(r"\bbills?\b|tanker|motor|fine", title, re.I):
        return None, None, "low"
    pub = to_ist(published)
    for block in (title, text[:600]):
        for t in _tokens(block):
            if t.kind not in ("date", "weekday"):
                continue
            # "on Dec 23", "on Wednesday, December 23": a day ahead, not "till Nov 13"
            if not re.search(r"\bon\s+(?:\w+,?\s+)?$", block[max(0, t.start - 20):t.start], re.I):
                continue
            day = _resolve_date(t, pub)
            if pub.date() < day.date() <= (pub + timedelta(days=45)).date():
                return day, None, "day"
    return None, None, "low"


def _window_with_title_day(text, title, published, day_tok):
    # Re-run with token positions from the title mapped to a day only.
    return _window_in(text, published, default_day=_Tok(day_tok.kind, -1, -1, day_tok.value))


def _duration_hours(text: str) -> Optional[int]:
    m = DURATION_RE.search(text)
    if m:
        n = int(m.group("n"))
        if 1 <= n <= 96:
            return n
    m = WORD_DURATION_RE.search(text)
    if m:
        return WORD_DURATION[m.group("w").lower()]
    return None


def find_window(title: str, text: str, published: datetime):
    """Return (start, end, confidence)."""
    # A day named in the title ("... on Wednesday") is the fallback for
    # notices whose body says only "from 10 am to 8 pm".
    # Failing that, the first day named early in the text ("on Wednesday 23 Dec").
    title_days = [t for t in _tokens(title) if t.kind in ("date", "weekday")]
    title_days += [t for t in _tokens(text[:600]) if t.kind in ("date", "weekday")]
    pub = to_ist(published)
    rel = re.search(r"\b(today|tomorrow)\b", title, re.I)
    if rel:
        d = pub + timedelta(days=1 if rel.group(1).lower() == "tomorrow" else 0)
        title_days.insert(0, _Tok("date", -1, -1, (d.year, d.month, d.day)))
    found = _window_in(text, published)
    if found is None and title_days:
        found = _window_with_title_day(text, title, published, title_days[0])
    if found is None:
        return _day_only(title, text, published)
    start, end, both = found
    if end is None:
        hours = _duration_hours(f"{title} {text}")
        if hours:
            end = start + timedelta(hours=hours)
            both = True
    # Guard against nonsense: a cut weeks after the story, or a month long.
    pub = to_ist(published)
    if start < pub - timedelta(days=2) or start > pub + timedelta(days=45):
        return start, end, "low"
    if end is not None and (end - start) > timedelta(days=4):
        return start, None, "low"
    return start, end, "high" if both else "low"


# --- Areas -----------------------------------------------------------------

_INC = r"includ(?:ed|es|ing|e)\s*:?"
AREA_TRIGGERS = re.compile(
    rf"(?:affected areas (?:are|{_INC})|areas (?:which|that) will be affected {_INC}"
    rf"|areas (?:likely to be |to be )?affected (?:by the (?:disruption|interruption) )?(?:{_INC}|are)"
    r"|areas (?:likely to be )?affected(?: by the (?:disruption|interruption))?\s*:"
    rf"|areas {_INC}|disrupting supply in|supply (?:will be|would be) stopped in"
    r"|supply (?:will|would) be (?:disrupted|stopped|halted|affected|interrupted) in(?=\s+[A-Z][^.]*,[^.]*,|\s+[A-Z][\w.' -]{1,40}(?:,\s*[A-Z][\w.' -]{1,40})*\s+and\s+[A-Z])"
    r"|following areas[^:.]*:|areas such as|localities such as|areas like"
    rf"|areas in the city and suburbs {_INC}|(?:several|many|some) areas,? {_INC}|localities,? {_INC}"
    rf"|areas where [^.,:]{{0,60}}? (?:{_INC}|are)|low[- ]pressure suppl(?:y|ies) will be (?:at|in)"
    # "... from 10 pm on June 25 in Shaikpet, Jubilee Hills, ..."
    r"|(?:(?<=\bam )|(?<=\bpm )|(?<=noon )|(?<=\d ))in(?=\s+[A-Z][^.]*,[^.]*,|\s+[A-Z][\w.' -]{1,40}(?:,\s*[A-Z][\w.' -]{1,40})*\s+and\s+[A-Z]))\s*",
    re.I,
)
_STOPWORDS = re.compile(
    r"\b(?:the|parts? of|areas? under|areas|area|sections?|limits|reservoir limits|surrounding areas"
    r"|partially|partly|other areas|and other|nearby areas|bulk connections in and around|apart from"
    r"|bulk consumers including|bulk connections around|bulk connections|jurisdiction of)\b",
    re.I,
)
_VERBY = re.compile(
    r"\b(?:will|would|said|has|have|is|are|was|were|due|because|press release|according|urged|appealed"
    r"|advised|requested|consumers|residents|officials|board|hmwssb|pipeline|repair|works?)\b",
    re.I,
)


def _split_list(chunk: str) -> list[str]:
    chunk = re.sub(r"\([^)]*\)", lambda m: m.group(0).replace(",", " ").replace(" and ", " & "), chunk)
    chunk = re.sub(r"\bin and around\b", "around", chunk, flags=re.I)
    # "Similarly, in the Rajiv Nagar ward, A, B and C will be hit, while D in the X ward ..."
    chunk = re.sub(r"\b(?:similarly,?\s*)?in the [\w ]{2,30}? ward,?", ",", chunk, flags=re.I)
    chunk = re.sub(r"\bwill be (?:hit|affected)\b|\bwhile\b", ",", chunk, flags=re.I)
    parts = re.split(r",|;|\band\b|\n|\s&\s", chunk)
    out = []
    for p in parts:
        # "Balanagar due to maintenance works", "Begumpet until the works are completed"
        p = re.sub(r"\s+(?:due to|owing to|until|till|has been|have been|for want of)\b.*$", "", p.strip(), flags=re.I)
        p = re.sub(r"^[^\w(]+|[^\w)]+$", "", p)
        if p.count("(") > p.count(")"):
            p = p.replace("(", " ").strip()
        if p.count(")") > p.count("("):
            p = p.replace(")", " ").strip()
        if TIME_RE.search(p) or DATE_RE.search(p) or WEEKDAY_RE.search(p):
            continue
        p = _STOPWORDS.sub(" ", p)
        p = re.sub(r"\(\s*\)", " ", p)
        p = re.sub(r"\s+", " ", p).strip(" .-:")
        if not p:
            continue
        if len(p.split()) >= 4 and p[0].islower():
            continue
        p = re.sub(r"^(?:in|at|also|like|as well as|includ\w*)\s+", "", p, flags=re.I)
        if re.match(r"(?:where|under|division|which|that)\b", p, re.I):
            continue
        if not p or len(p) > 60 or len(p) < 2:
            continue
        if _VERBY.search(p) and len(p.split()) > 3:
            continue
        if re.search(r"\b(?:said|stated|added|informed|will be|located)\b", p, re.I):
            continue
        out.append(p)
    return out


def _sentence_end(text: str, i: int) -> int:
    """End of the sentence starting near i; ignores 'No. 9', 'S.R. Nagar' style dots."""
    n = len(text)
    j = i
    while j < n:
        c = text[j]
        if c == "\n":
            return j
        if c == "." and (j + 1 >= n or text[j + 1] in " \n"):
            prev = text[max(i, j - 4):j]
            if re.search(r"(?:\bNo|\b[A-Z]|\bSt|\bMr|\bDr)$", prev):
                j += 1
                continue
            return j
        j += 1
    return n


def extract_areas(text: str) -> tuple[list[str], str]:
    """Pull the list of affected localities out of the notice text."""
    chunks = []
    for m in AREA_TRIGGERS.finditer(text):
        end = _sentence_end(text, m.end())
        chunk = text[m.end():end]
        if chunk.count(",") < 1 and (len(chunk) > 60 or TIME_RE.search(chunk) or DATE_RE.search(chunk)):
            continue
        chunks.append(chunk)
        # Long notices continue the list over the next lines/sentences.
        rest = text[end + 1:]
        for line in re.split(r"(?<=\.)\s+|\n", rest)[:12]:
            line = line.strip()
            if not line:
                continue
            if line.count(",") >= 2 and len(_VERBY.findall(line)) <= 1:
                chunks.append(line)
            elif re.match(r"^(?:in the|similarly|meanwhile)", line, re.I) and line.count(",") >= 2:
                chunks.append(re.sub(r"^.*?(?:affected|hit|include|:)\s*", "", line) if ":" in line else line)
            else:
                break
        if sum(c.count(",") for c in chunks) >= 3:
            break
    areas: list[str] = []
    seen = set()
    for c in chunks:
        for a in _split_list(c):
            a2 = _STOPWORDS.sub(" ", a)
            a2 = re.sub(r"\s+", " ", a2).strip(" .-")
            key = a2.lower()
            if a2 and key not in seen and not re.fullmatch(r"\d+|[a-z]", key):
                seen.add(key)
                areas.append(a2)
    return areas, "\n".join(chunks)


REASON_RE = re.compile(
    r"(?:due to|to install|to take up|for the installation of|as part of|to facilitate|to address|to fix|"
    r"to repair|for repair|to attend|replacement of|repairs? (?:to|of|on))\s+([^.]{8,160})",
    re.I,
)


def extract_reason(text: str) -> str:
    m = REASON_RE.search(text)
    if not m:
        return ""
    s = m.group(0).strip()
    return s[0].upper() + s[1:]


# --- Entry point ----------------------------------------------------------

def parse_item(url: str, title: str, body: str, published: datetime, source: str = "") -> Notice:
    text = clean_text(body)
    title = html.unescape(title or "").strip()
    kind = classify(title, text)
    n = Notice(url=url, title=title, source=source, published=to_ist(published), kind=kind, text=text)
    if kind in ("planned", "ongoing", "postponed"):
        n.areas, n.areas_text = extract_areas(text)
        n.reason = extract_reason(text)
    if kind == "planned":
        n.start, n.end, n.confidence = find_window(title, text, published)
        if n.confidence == "day":
            n.duration = _duration_hours(f"{title} {text}")
        if n.start is None:
            n.kind = "ongoing" if CUT.search(title) else "other"
    return n

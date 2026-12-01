"""Deterministic rating, action and outlook parsers. No LLM, no guessed numbers."""
from __future__ import annotations

import re

# Higher score = stronger credit. Drift = new - old (positive = improvement).
LT_ORDER = [
    "AAA", "AA+", "AA", "AA-", "A+", "A", "A-",
    "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-",
    "B+", "B", "B-", "CCC+", "CCC", "CCC-", "CC", "C+", "C", "C-", "D",
]
ST_ORDER = ["A1+", "A1", "A2+", "A2", "A3+", "A3", "A4+", "A4", "D"]
LT_SCORE = {r: len(LT_ORDER) - i for i, r in enumerate(LT_ORDER)}
ST_SCORE = {r: len(ST_ORDER) - i for i, r in enumerate(ST_ORDER)}

AGENCY_PREFIX = r"(?:CRISIL|Crisil|CARE|ICRA|IND-Ra|Ind-Ra|\bIND\b|BWR|IVR|ACUITE|Acuité|Acute)"
CORE_LT = r"(AAA|AA[+-]|AA|A[+-]|A|BBB[+-]|BBB|BB[+-]|BB|B[+-]|B|CCC[+-]|CCC|CC|C[+-]|C|D)"
CORE_ST = r"(A1\+|A1|A2\+|A2|A3\+|A3|A4\+|A4)"
MOD = r"(?:\s*\((?:CE|SO|IR|FY)\))?"

# Agency-prefixed tokens, or a short/long-term symbol with a rating-like boundary (not the letter D/C/A inside words).
RATING_TOKEN = re.compile(
    rf"\[?{AGENCY_PREFIX}\]?\s*(?:Provisional\s+)?(?:{CORE_ST}|{CORE_LT}){MOD}",
    re.I,
)

OUTLOOK_RE = re.compile(r"\b(Stable|Positive|Negative)\b", re.I)
WATCH_RE = re.compile(r"watch(?:\s+with)?\s+(Negative|Positive|Developing)|Rating Watch with (Negative|Positive|Developing)", re.I)
INC_RE = re.compile(r"issuer not co-?operating|not cooperating|non-cooperating|noncooperating", re.I)

def canonical_rating(token: str | None) -> dict | None:
    if not token:
        return None
    t = token.strip().replace("’", "'").replace("‘", "'")
    t = re.sub(r"provisional\s+", "", t, flags=re.I)
    t = re.sub(r"[\[\]]", " ", t).strip()
    t = re.sub(rf"^{AGENCY_PREFIX}\s*", "", t, flags=re.I).strip()
    # drop trailing outlook in parentheses e.g. A+(Stable)
    t = re.sub(r"\((?:stable|positive|negative|ce|so|ir|fy)\)", "", t, flags=re.I)
    suffix = None
    m = re.search(r"\((CE|SO|IR|FY)\)", t, re.I)
    if m:
        suffix = m.group(1).upper()
        t = t[: m.start()] + t[m.end():]
    t = re.sub(r"\s+", "", t).upper()
    if t.startswith("IND") and t != "IND":
        t = t[3:]
    if t in ST_SCORE and t != "D":
        return {"rating": t, "scale": "short_term", "score": ST_SCORE[t], "modifier": suffix}
    if t in LT_SCORE:
        return {"rating": t, "scale": "long_term", "score": LT_SCORE[t], "modifier": suffix}
    return None


def extract_ratings(text: str) -> list[dict]:
    found = []
    seen = set()
    if not text:
        return found
    t = text.replace("’", "'").replace("‘", "'")
    for m in RATING_TOKEN.finditer(t):
        c = canonical_rating(m.group(0))
        if not c:
            continue
        key = (c["scale"], c["rating"], c.get("modifier"))
        if key in seen:
            continue
        seen.add(key)
        found.append(c)
    return found


def extract_outlook(text: str) -> str | None:
    if not text:
        return None
    # last explicit outlook wins
    ms = list(OUTLOOK_RE.finditer(text))
    if not ms:
        return None
    # ignore "Outlook:" headers without value; we already require the word
    return ms[-1].group(1).capitalize()


def extract_watch(text: str) -> str | None:
    if not text or not re.search(r"\bwatch\b", text, re.I):
        return None
    if re.search(r"removed from (?:rating )?watch|off rating watch", text, re.I):
        return "resolved"
    m = re.search(r"watch(?:\s+with)?(?:\s+with)?\s+(Negative|Positive|Developing)", text, re.I)
    if m:
        return m.group(1).lower()
    m = re.search(r"Rating Watch with (Negative|Positive|Developing)", text, re.I)
    if m:
        return m.group(1).lower()
    return "watch"


def has_inc(text: str) -> bool:
    return bool(text and INC_RE.search(text))


def classify_action(heading: str) -> dict:
    """Return action type and flags from an agency headline or rating-action sentence."""
    h = (heading or "").lower().replace("’", "'").replace("‘", "'")
    inc = has_inc(h)
    watch = extract_watch(heading or "")
    # default / D
    if re.search(r"\bdefault\b|(?:crisil|care|icra|ind|bwr|ivr|acuite)\s+d\b|'ind d'|\bind d\b", h) and re.search(
        r"downgrad|migrat|revis|assign|default", h
    ):
        action = "default"
        counted, negative = True, True
    elif "downgrad" in h:
        action = "downgrade_inc" if inc else "downgrade"
        counted, negative = True, True
    elif "upgrad" in h:
        action = "upgrade"
        counted, negative = True, False
    elif watch == "resolved":
        action, counted, negative = "watch_resolved", False, False
    elif watch == "negative":
        action, counted, negative = "watch_negative", True, True
    elif watch in ("positive", "developing"):
        action, counted, negative = f"watch_{watch}", True, False
    elif re.search(r"outlook (revised|on .{0,160} to)|revises outlook|outlook revised", h):
        m = re.search(r"(?:outlook revised to|outlook (?:is )?revised to|to)\s*'?(negative|positive|stable)", h)
        dd = m.group(1) if m else "changed"
        action = "outlook_" + dd
        counted, negative = True, dd == "negative"
    elif inc and re.search(r"continue|maintain|remain", h):
        action, counted, negative = "inc_continues", False, False
    elif inc and re.search(r"migrat|revised|moved to|issuer not cooperating", h):
        action, counted, negative = "inc_new", False, False
    elif inc:
        action, counted, negative = "inc_new", False, False
    elif re.search(r"withdrawn|withdrawal", h):
        action, counted, negative = "withdrawn", False, False
    elif re.search(r"reaffirm|affirm", h):
        action, counted, negative = "reaffirm", True, False
    elif re.search(r"\bassign", h) or "provisional rating to final" in h or "converted from provisional" in h:
        action, counted, negative = "assigned", True, False
    elif re.search(r"migrat(ed|ion) to", h):
        action, counted, negative = "migrated", False, False
    else:
        action, counted, negative = "other", False, False
    return {
        "action": action,
        "counted": counted,
        "negative": negative,
        "inc": inc,
        "watch": watch,
        "outlook": extract_outlook(heading or ""),
    }


def parse_from_to(text: str) -> tuple[dict | None, dict | None]:
    """Best-effort old/new long-term ratings from 'upgraded from X to Y' style phrases."""
    if not text:
        return None, None
    t = text.replace("’", "'").replace("‘", "'")
    m = re.search(
        r"(?:upgraded|downgraded|revised|migrated)\s+from\s+(.{0,80}?)\s+to\s+(.{0,80})",
        t,
        re.I,
    )
    if m:
        olds = [r for r in extract_ratings(m.group(1)) if r["scale"] == "long_term"]
        news = [r for r in extract_ratings(m.group(2)) if r["scale"] == "long_term"]
        return (olds[0] if olds else None, news[0] if news else None)
    return None, None

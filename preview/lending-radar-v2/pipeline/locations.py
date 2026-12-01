"""Flag South Gujarat addresses only when the rationale states them. Never guess from the company name."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config/south_gujarat.json").read_text(encoding="utf-8"))

CUE = re.compile(
    r"\b(based in|based at|located at|located in|registered office|regd\.?\s*office|"
    r"corporate office|head\s*offic|headquarter|factory|plant|manufactur|facility|"
    r"facilities|works at|unit at|unit in|industrial estate|g\.?i\.?d\.?c\.?|gidc|"
    r"office at|office in|site at|site in|works in|factory at|plant at|plant in|"
    r"manufacturing (?:unit|facility|plant)|gujarat)\b",
    re.I,
)

# Build place -> district map. Longer places first.
PLACE_MAP: list[tuple[str, str, re.Pattern]] = []
for dist, meta in CFG["districts"].items():
    for place in meta["places"]:
        PLACE_MAP.append((place, dist, re.compile(r"\b" + re.escape(place) + r"\b", re.I)))
PLACE_MAP.sort(key=lambda x: len(x[0]), reverse=True)

AMBIGUOUS = {k.lower() for k in CFG.get("ambiguous_places", {})}
AMBIG_NEED = re.compile(r"\b(Surat|Hazira|Kosamba|Olpad|Bharuch|Ankleshwar|Gujarat|Vyara|Songadh|Valsad|Vapi)\b", re.I)


def _sentence_window(text: str, start: int, end: int, radius: int = 140) -> str:
    a = max(0, start - radius)
    b = min(len(text), end + radius)
    return text[a:b]


def extract_south_gujarat(text: str) -> dict:
    """Return districts/places only when an address cue is near the place name."""
    if not text:
        return {"districts": [], "places": [], "snippets": []}
    # collapse broken spaces often seen in scraped HTML ("c ompany", "L imi t e d")
    t = re.sub(r"([A-Za-z]) \s*([a-z])", r"\1\2", text)
    t = re.sub(r"\s+", " ", t)
    found_d = []
    found_p = []
    snippets = []
    seen = set()
    for place, dist, rx in PLACE_MAP:
        for m in rx.finditer(t):
            key = (dist, place.lower())
            if key in seen:
                continue
            win = _sentence_window(t, m.start(), m.end())
            if place.lower() in AMBIGUOUS and not AMBIG_NEED.search(win):
                continue
            if not CUE.search(win) and not re.search(r"\b" + re.escape(place) + r"\s*[,(\-]|,\s*Gujarat", win, re.I):
                # allow tight "Surat (Gujarat)" / "Surat-based" / "Surat, Gujarat"
                if not re.search(rf"\b{re.escape(place)}\s*(\(|-|,)\s*(Gujarat|based)", win, re.I) and not re.search(
                    rf"\b{re.escape(place)}-based\b", win, re.I
                ):
                    continue
            seen.add(key)
            if dist not in found_d:
                found_d.append(dist)
            if place not in found_p:
                found_p.append(place)
            snippets.append({"place": place, "district": dist, "snippet": win.strip()[:240]})
    return {"districts": found_d, "places": found_p, "snippets": snippets[:6]}

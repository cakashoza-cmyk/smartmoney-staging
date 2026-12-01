import re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
WORDS = [r"\bstrong buy\b", r"\bbuy (call|rating|signal|recommendation|now)\b",
         r"\bsell (call|rating|signal|recommendation|now)\b",
         r"\b(should|must) (buy|sell|own|hold|invest)\b", r"\btarget price", r"\bprice target",
         r"\bstop[- ]?loss\b", r"\bundervalued\b", r"\bovervalued\b", r"\bmultibagger",
         r"\btop picks?\b", r"\boutperform", r"\bupside\b", r"\battractive", r"\brecommend"]
ALLOW = [
    "Not a recommendation to buy, sell or hold any security",
    "not a recommendation to buy, sell or hold any security",
    "Not a recommendation.",
    "it is not a recommendation.",
    "No recommendations, no invented numbers",
    "not a buy, sell or target call",
    "not a view on what to buy or sell",
]

def test_ui_and_docs_have_no_recommendation_language():
    files = [ROOT / "index.html", ROOT / "app.js", ROOT / "README.md"]
    files += list((ROOT / "pipeline").glob("*.py"))
    hits = []
    for p in files:
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8")
        for a in ALLOW:
            text = text.replace(a, " ")
        for w in WORDS:
            for m in re.finditer(w, text, re.I):
                hits.append(f"{p.name}: {m.group(0)}")
    assert hits == [], hits

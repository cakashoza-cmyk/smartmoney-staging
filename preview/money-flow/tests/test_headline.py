import sys, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pipeline.headline import build_headline
from pipeline.build import DISCLAIMER, assemble

BANNED = re.compile(
    r"\bstrong buy\b|\bbuy (call|rating|signal|recommendation|now)\b|"
    r"\bsell (call|rating|signal|recommendation|now)\b|"
    r"\b(should|must) (buy|sell|own|hold|invest)\b|"
    r"\btarget price|\bprice target|\bstop[- ]?loss\b|"
    r"\bundervalued\b|\bovervalued\b|\bmultibagger|\btop picks?\b|"
    r"\boutperform|\bupside\b|\battractive|\brecommend",
    re.I,
)


def test_headline_uses_official_numbers():
    h = build_headline({
        "as_of": "2026-12-01",
        "fpi_windows": {"1w": {"status": "ok", "value": 2778.24, "observations": 5, "last": "2026-11-30", "end": "2026-11-30"}},
        "nse_windows": {"1w": {"status": "insufficient_data"}, "available_days": 6, "last": "2026-11-30"},
        "amfi_latest": {"period": "2026-10-31", "equity_open_ended": 1234.5, "small_cap": 100.0, "mid_cap": 50.0, "large_cap": 10.0},
        "sector_latest": {
            "period_end": "2026-11-15",
            "top_in": {"industry": "Financial Services", "value": 5000},
            "top_out": {"industry": "Information Technology", "value": -2000},
        },
    })
    assert 3 <= len(h["lines"]) <= 4
    text = " ".join(h["lines"])
    assert "2778" in text.replace(",", "") or "2,778" in text
    assert "NSDL" in text
    assert "AMFI" in text
    assert "Financial Services" in text
    assert "Information Technology" in text
    assert not BANNED.search(text)
    assert not BANNED.search(h["method"])


def test_headline_insufficient_not_zero():
    h = build_headline({"as_of": "2026-12-01", "fpi_windows": {"1w": {"status": "insufficient_data"}}})
    text = " ".join(h["lines"]).lower()
    assert "insufficient data" in text
    # must not claim a zero week
    assert "net ₹0 cr of indian equity in the week" not in text


def test_assemble_empty_does_not_zero_fill():
    b = assemble({}, [])
    assert b["investor_type"]["fpi_nsdl"]["windows"]["12m"]["value"] is None
    assert b["investor_type"]["fpi_nsdl"]["windows"]["12m"]["status"] == "insufficient_data"
    assert b["meta"]["disclaimer"] == DISCLAIMER
    assert b["analyst_notes"]["notes"] == []
    assert "separate" in b["analyst_notes"]["label"].lower()

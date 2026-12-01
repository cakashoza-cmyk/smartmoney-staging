import sys
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from signals import company_signal, industry_metrics, _stance_industry


def _a(**kw):
    base = dict(company="X", agency="CRISIL", date="2026-06-01", action="reaffirm", counted=True,
                negative=False, inc=False, new_rating="BBB", new_rating_scale="long_term", new_score=15,
                old_rating=None, old_score=None, outlook="Stable", rationale_url="https://example.com/r")
    base.update(kw)
    return base


def test_industry_metrics_counts():
    acts = [
        _a(action="upgrade", date="2026-08-01"),
        _a(action="upgrade", date="2026-07-01"),
        _a(action="downgrade", date="2026-05-01"),
        _a(action="inc_new", inc=True, date="2026-09-01", counted=False),
        _a(action="unknown", date="2026-09-02"),
    ]
    m = industry_metrics(acts, date(2026, 12, 1), 12)
    assert m["upgrades"] == 2
    assert m["downgrades"] == 1
    assert m["inc_moves"] == 1
    assert m["actions"] == 4  # unknown excluded
    assert m["downgrade_share_of_up_down"] == round(1 / 3, 4)


def test_company_default_is_avoid():
    sig = company_signal([_a(action="default", new_rating="D", new_score=1, date="2026-11-01")], date(2026, 12, 1))
    assert sig["stance"] == "Avoid"


def test_company_ig_reaffirm_is_ok():
    sig = company_signal([_a(action="reaffirm", new_rating="A", new_score=18, outlook="Stable", date="2026-10-01")], date(2026, 12, 1))
    assert sig["stance"] == "OK"


def test_insufficient_when_empty():
    sig = company_signal([], date(2026, 12, 1))
    assert sig["stance"] == "Insufficient data"

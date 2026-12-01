import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from classify import canonical_rating, classify_action, extract_ratings, parse_from_to
from locations import extract_south_gujarat


def test_crisil_upgrade_heading():
    h = "Truere Green Private Limited:Rating upgraded to 'Crisil BBB+ / Stable'"
    c = classify_action(h)
    assert c["action"] == "upgrade"
    assert c["counted"] and not c["negative"]
    r = extract_ratings(h)
    assert any(x["rating"] == "BBB+" and x["scale"] == "long_term" for x in r)
    assert c["outlook"] == "Stable"


def test_inc_new():
    h = ("Rosata Vitrified Private Limited:Issuer not cooperating, based on best-available information; "
         "Ratings revised to 'Crisil B/Stable/Crisil A4 Issuer not cooperating'")
    c = classify_action(h)
    assert c["inc"] is True
    assert c["action"] in {"inc_new", "downgrade_inc"}
    assert c["counted"] is False or c["action"] == "downgrade_inc"


def test_indra_affirm():
    h = "India Ratings Affirms National Highways Infra Trust and Its Debt Instruments at ‘IND AAA’/Stable"
    c = classify_action(h)
    assert c["action"] == "reaffirm"
    r = extract_ratings(h)
    assert any(x["rating"] == "AAA" for x in r)


def test_icra_assign():
    h = "HITECH METALEX PRIVATE LIMITED: [ICRA]A+(Stable)/[ICRA]A1; assigned"
    c = classify_action(h)
    assert c["action"] == "assigned"
    r = extract_ratings(h)
    assert any(x["rating"] == "A+" and x["scale"] == "long_term" for x in r)
    assert any(x["rating"] == "A1" and x["scale"] == "short_term" for x in r)


def test_from_to():
    old, new = parse_from_to("Upgraded from CARE BB+; Stable / CARE A4+ to CARE BBB-; Stable / CARE A3")
    assert old and old["rating"] == "BB+"
    assert new and new["rating"] == "BBB-"
    assert new["score"] > old["score"]


def test_canonical_d():
    assert canonical_rating("Crisil D")["rating"] == "D"


def test_location_surat_based():
    t = "About the company Surat (Gujarat)-based RPIPL is a private limited company and was incorporated in 2019."
    loc = extract_south_gujarat(t)
    assert "surat" in loc["districts"]
    assert "Surat" in loc["places"]


def test_location_plant_in_sarigam():
    t = ("The company has five marketing and sales offices - Mumbai, Silvassa, Vapi (Gujarat), Panchkula (Haryana). "
         "The company has also commenced operations at its paper manufacturing plant in Sarigam (Gujarat) from July 2020.")
    loc = extract_south_gujarat(t)
    assert "valsad" in loc["districts"]
    assert "Vapi" in loc["places"] or "Sarigam" in loc["places"]


def test_location_does_not_guess_from_name_only():
    t = "About the company The directors discussed a proposal. No factory is described."
    loc = extract_south_gujarat(t)
    assert loc["districts"] == []


def test_unknown_action_not_upgrade():
    c = classify_action("Rating Update : Triveni Almirah Private Limited")
    assert c["action"] == "other"
    assert c["counted"] is False

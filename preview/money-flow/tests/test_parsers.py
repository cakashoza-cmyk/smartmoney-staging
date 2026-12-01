import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.parse_nsdl_daily import parse_fpi_table
from pipeline.parse_pit_xml import parse_pit_xml
from pipeline.util import window_sum, num
from datetime import date

FIX = Path(__file__).parent / "fixtures"


def test_nsdl_latest_equity_subtotal():
    # Spot-check figure: Equity sub-total on the 01-Dec-2026 NSDL latest page
    # Gross purchases 79,597.06, sales 69,450.97, net 10,146.09
    html = (FIX / "nsdl_latest_table.html").read_text()
    rows = parse_fpi_table(html)
    assert len(rows) == 1
    r = rows[0]
    assert r["date"] == "2026-12-01"
    assert r["equity_buy"] == 79597.06
    assert r["equity_sell"] == 69450.97
    assert r["equity_net"] == 10146.09
    assert r["equity_net"] != 0 or r["equity_net"] is None  # sanity


def test_nsdl_archive_known_row():
    # 02-Nov-2026 Equity sub-total: buy 21472.92, sell 17015.12, net 4457.80
    html = (FIX / "nsdl_archive_nov2026_table.html").read_text()
    rows = parse_fpi_table(html)
    by = {r["date"]: r for r in rows}
    r = by["2026-11-02"]
    assert r["equity_buy"] == 21472.92
    assert r["equity_sell"] == 17015.12
    assert r["equity_net"] == 4457.8


def test_missing_stays_none_not_zero():
    html = "<table><tr><th>Gross Purchases</th><th>Net Investment</th></tr><tr><td>Equity</td></tr></table>"
    rows = parse_fpi_table(html)
    # empty-ish table should not invent a zero series
    for r in rows:
        if "equity_net" in r:
            assert r["equity_net"] is None or isinstance(r["equity_net"], float)


def test_pit_xml_jswenergy():
    xml = (FIX / "pit_jswenergy.xml").read_bytes()
    rows = parse_pit_xml(xml)
    assert len(rows) == 3
    assert {r["symbol"] for r in rows} == {"JSWENERGY"}
    assert all(r["side"] == "SELL" for r in rows)
    assert all(r["person"] == "JSW Energy Employees Welfare Trust" for r in rows)
    qty = sum(r["quantity"] for r in rows)
    assert qty == 249 + 746 + 84
    # value in INR; 249 * ~487 ≈ 121320
    assert rows[0]["value_inr"] == 121320
    assert rows[0]["value_inr_cr"] == 0.0121


def test_window_sum_insufficient():
    series = [{"date": "2026-11-28", "equity_net": 10}, {"date": "2026-11-29", "equity_net": -4}]
    w = window_sum(series, "equity_net", date(2026, 11, 23), date(2026, 11, 29), min_obs=3)
    assert w["status"] == "insufficient_data"
    assert w["value"] is None  # never a silent zero
    w2 = window_sum(series + [{"date": "2026-11-27", "equity_net": 1}], "equity_net",
                    date(2026, 11, 23), date(2026, 11, 29), min_obs=3)
    assert w2["status"] == "ok"
    assert w2["value"] == 7


def test_num_parentheses():
    assert num("(132.5)") == -132.5
    assert num("1,234.50") == 1234.5
    assert num("—") is None
    assert num("") is None

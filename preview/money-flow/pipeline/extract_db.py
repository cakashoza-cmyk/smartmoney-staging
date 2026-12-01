"""Read already-ingested official series from the Smart Money SQLite database (optional).

Does not change any existing tables. Used only as a source of previously fetched
AMFI, NSDL sector, NSE FII/DII, deals and Nifty 500 shareholding patterns.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from pathlib import Path

from .util import num


def open_db(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path))
    con.row_factory = sqlite3.Row
    return con


def fiidii_from_db(con) -> list[dict]:
    rows = con.execute("""
        SELECT period_end, metric, value FROM observations
        WHERE source_id='nse_fiidii' AND metric IN
          ('fii_net_cash_inr_cr','fii_buy_cash_inr_cr','fii_sell_cash_inr_cr',
           'dii_net_cash_inr_cr','dii_buy_cash_inr_cr','dii_sell_cash_inr_cr')
        ORDER BY period_end
    """).fetchall()
    by: dict[str, dict] = {}
    for r in rows:
        rec = by.setdefault(r["period_end"], {"date": r["period_end"], "source_id": "nse_fiidii",
                                               "source_url": "https://www.nseindia.com/reports/fii-dii",
                                               "label": "VERIFIED FACT"})
        m = r["metric"]
        rec[m.replace("_cash_inr_cr", "")] = r["value"]
    return [by[k] for k in sorted(by)]


def amfi_from_db(con) -> list[dict]:
    rows = con.execute("""
        SELECT o.entity_id, o.period_end, o.metric, o.value, d.url
        FROM observations o
        LEFT JOIN source_documents d ON d.doc_id=o.doc_id
        WHERE o.source_id='amfi_monthly' AND o.metric IN ('mf_net_inflow_inr_cr','mf_aum_inr_cr')
        ORDER BY o.period_end, o.entity_id
    """).fetchall()
    by: dict[tuple, dict] = {}
    for r in rows:
        key = (r["entity_id"], r["period_end"])
        rec = by.setdefault(key, {
            "entity_id": r["entity_id"],
            "period_end": r["period_end"],
            "source_id": "amfi_monthly",
            "source_url": r["url"] or "https://www.amfiindia.com/research-information/amfi-monthly",
            "label": "VERIFIED FACT",
        })
        rec["name"] = _amfi_name(r["entity_id"])
        rec["section"] = _amfi_section(r["entity_id"])
        if r["metric"] == "mf_net_inflow_inr_cr":
            rec["net_inflow_inr_cr"] = r["value"]
        else:
            rec["aum_inr_cr"] = r["value"]
    return list(by.values())


def _amfi_section(eid: str) -> str | None:
    if eid == "amfi_grand_total":
        return None
    if not eid.startswith("amfi_"):
        return None
    body = eid[5:]
    if "__" in body:
        sec, _ = body.split("__", 1)
        return sec.replace("_", " ")
    return None


def _amfi_name(eid: str) -> str:
    if eid == "amfi_grand_total":
        return "Grand total"
    if "__" in eid:
        return eid.split("__", 1)[1].replace("_", " ")
    return eid.replace("amfi_", "").replace("_", " ")


def nsdl_sector_from_db(con) -> list[dict]:
    rows = con.execute("""
        SELECT o.entity_id, o.metric, o.period_start, o.period_end, o.value, d.url
        FROM observations o
        LEFT JOIN source_documents d ON d.doc_id=o.doc_id
        WHERE o.source_id='nsdl_fpi_sector'
          AND o.metric IN ('fpi_net_equity_inr_cr','fpi_net_total_inr_cr','fpi_auc_equity_inr_cr')
        ORDER BY o.period_end, o.entity_id
    """).fetchall()
    names = {r[0]: r[1] for r in con.execute("SELECT industry_id, name FROM industries")}
    out = []
    for r in rows:
        out.append({
            "industry_id": r["entity_id"],
            "industry": names.get(r["entity_id"], r["entity_id"].replace("_", " ")),
            "metric": r["metric"],
            "period_start": r["period_start"],
            "period_end": r["period_end"],
            "value": r["value"],
            "source_id": "nsdl_fpi_sector",
            "source_url": r["url"] or "https://www.fpi.nsdl.co.in/web/Reports/FPI_Fortnightly_Selection.aspx",
            "label": "VERIFIED FACT",
        })
    return out


def deals_from_db(con, since: str = "2025-01-01") -> list[dict]:
    rows = con.execute("""
        SELECT t.txn_id, t.txn_date, t.side, t.quantity, t.price, t.amount_inr_cr, t.instrument,
               t.description, c.symbol, c.name, i.name AS investor, g.name AS group_name
        FROM transactions t
        LEFT JOIN companies c ON c.company_id=t.company_id
        LEFT JOIN investors i ON i.investor_id=t.investor_id
        LEFT JOIN investor_groups g ON g.group_id=i.group_id
        WHERE t.source_id='nse_deals' AND t.txn_date>=?
        ORDER BY t.txn_date
    """, (since,)).fetchall()
    out = []
    for r in rows:
        kind = "block" if r["instrument"] and "block" in r["instrument"] else "bulk"
        out.append({
            "id": r["txn_id"],
            "date": r["txn_date"],
            "symbol": r["symbol"],
            "name": r["name"],
            "client": r["investor"] or r["group_name"],
            "group": r["group_name"],
            "side": r["side"],
            "quantity": r["quantity"],
            "price": r["price"],
            "amount_inr_cr": r["amount_inr_cr"],
            "kind": kind,
            "source_id": "nse_deals",
            "source_url": "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
            "label": "VERIFIED FACT",
        })
    return out


def shp_from_db(con) -> dict:
    """Nifty 500 category shareholding, two most recent filings per company."""
    cos = con.execute("""
        SELECT company_id, symbol, name, industry_id, index_membership
        FROM companies
        WHERE listed=1 AND index_membership LIKE '%NIFTY 500%'
    """).fetchall()
    ids = [r["company_id"] for r in cos]
    if not ids:
        return {"universe": "Nifty 500", "companies": 0, "rows": [], "note": "No Nifty 500 companies in the database."}
    # category holdings
    q_marks = ",".join("?" * len(ids))
    own = con.execute(f"""
        SELECT company_id, period_end, holder_category, pct
        FROM ownership
        WHERE company_id IN ({q_marks})
          AND holder_category IN ('promoter','mf','fpi1','fpi2','foreign_inst_total','dii_total','public')
          AND pct IS NOT NULL
        ORDER BY period_end
    """, ids).fetchall()
    # company -> period -> cats
    book: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(dict))
    for r in own:
        book[r["company_id"]][r["period_end"]][r["holder_category"]] = r["pct"]

    info = {r["company_id"]: dict(r) for r in cos}
    rows = []
    quarters = set()
    for cid, periods in book.items():
        ps = sorted(periods)
        if len(ps) < 1:
            continue
        cur_p = ps[-1]
        prev_p = ps[-2] if len(ps) >= 2 else None
        cur, prev = periods[cur_p], periods.get(prev_p or "", {})

        def packed(cat_alias, keys):
            def pick(d):
                vals = [d[k] for k in keys if k in d and d[k] is not None]
                if not vals:
                    return None
                # fpi1+fpi2 if both requested and present
                if keys == ["fpi1", "fpi2"]:
                    if "fpi1" in d or "fpi2" in d:
                        return round((d.get("fpi1") or 0) + (d.get("fpi2") or 0), 4)
                    return d.get("foreign_inst_total")
                return vals[0]
            a, b = pick(cur), pick(prev) if prev_p else None
            ch = round(a - b, 4) if a is not None and b is not None else None
            return a, b, ch

        fii_now, fii_prev, fii_ch = packed("fii", ["fpi1", "fpi2"])
        if fii_now is None:
            fii_now, fii_prev, fii_ch = packed("fii", ["foreign_inst_total"])
        rec = {
            "id": cid,
            "symbol": info[cid]["symbol"],
            "name": info[cid]["name"],
            "industry_id": info[cid]["industry_id"],
            "period": cur_p,
            "prev_period": prev_p,
        }
        for label, keys in (("promoter", ["promoter"]), ("mf", ["mf"]),
                            ("dii", ["dii_total"]), ("public", ["public"])):
            a, b, ch = packed(label, keys)
            rec[f"{label}_pct"] = a
            rec[f"{label}_prev"] = b
            rec[f"{label}_chg_pp"] = ch
        rec["fii_pct"], rec["fii_prev"], rec["fii_chg_pp"] = fii_now, fii_prev, fii_ch
        rec["source_id"] = "nse_shp"
        rec["source_url"] = "https://www.nseindia.com/companies-listing/corporate-filings-shareholding-pattern"
        rec["label"] = "VERIFIED FACT"
        rows.append(rec)
        quarters.add(cur_p)
        if prev_p:
            quarters.add(prev_p)

    return {
        "universe": "Nifty 500",
        "companies": len(rows),
        "nifty500_listed": len(cos),
        "quarters_present": sorted(quarters),
        "rows": rows,
        "note": "Category percentages from NSE shareholding-pattern XBRL for Nifty 500 constituents. A change is the net movement between a company's two latest filings, not trades. A holder below the disclosure threshold is invisible.",
    }


def mf_sector_from_db(con) -> dict:
    """Month-end AUM by NSE industry from parsed AMC monthly portfolio files (active schemes)."""
    groups = con.execute("""
        SELECT i.group_id, count(*) n, min(o.period_end), max(o.period_end)
        FROM ownership o JOIN investors i ON i.investor_id=o.investor_id
        WHERE o.holder_category='mf_portfolio' AND o.scheme_flag='active'
        GROUP BY 1
    """).fetchall()
    if not groups:
        return {"status": "insufficient_data", "reason": "No AMC monthly portfolio files in the database.",
                "amcs": [], "shifts": []}
    amcs = [{"group": r[0], "rows": r[1], "from": r[2], "to": r[3]} for r in groups]
    months = [r[0] for r in con.execute("""
        SELECT DISTINCT period_end FROM ownership
        WHERE holder_category='mf_portfolio' AND scheme_flag='active' ORDER BY 1
    """)]
    if len(months) < 2:
        return {"status": "insufficient_data",
                "reason": "Need two consecutive month-end AMC portfolio files to show an allocation shift.",
                "amcs": amcs, "months": months, "shifts": []}
    prev, cur = months[-2], months[-1]
    names = {r[0]: r[1] for r in con.execute("SELECT industry_id, name FROM industries")}
    q = """
        SELECT c.industry_id, o.period_end, sum(o.value_inr_cr) v
        FROM ownership o
        JOIN investors i ON i.investor_id=o.investor_id
        JOIN companies c ON c.company_id=o.company_id
        WHERE o.holder_category='mf_portfolio' AND o.scheme_flag='active'
          AND o.period_end IN (?, ?) AND c.industry_id IS NOT NULL
        GROUP BY 1, 2
    """
    raw = con.execute(q, (prev, cur)).fetchall()
    by = defaultdict(dict)
    totals = {prev: 0.0, cur: 0.0}
    for r in raw:
        if r["v"] is None:
            continue
        by[r["industry_id"]][r["period_end"]] = r["v"]
        totals[r["period_end"]] += r["v"]
    if totals[prev] <= 0 or totals[cur] <= 0:
        return {"status": "insufficient_data", "reason": "Portfolio values missing for one of the two months.",
                "amcs": amcs, "months": months, "shifts": []}
    shifts = []
    for ind, d in by.items():
        v0, v1 = d.get(prev), d.get(cur)
        if v0 is None and v1 is None:
            continue
        s0 = (v0 / totals[prev] * 100) if v0 is not None else None
        s1 = (v1 / totals[cur] * 100) if v1 is not None else None
        shifts.append({
            "industry_id": ind,
            "industry": names.get(ind, ind),
            "value_prev_cr": None if v0 is None else round(v0, 2),
            "value_cur_cr": None if v1 is None else round(v1, 2),
            "share_prev_pct": None if s0 is None else round(s0, 3),
            "share_cur_pct": None if s1 is None else round(s1, 3),
            "share_chg_pp": None if s0 is None or s1 is None else round(s1 - s0, 3),
            "value_chg_cr": None if v0 is None or v1 is None else round(v1 - v0, 2),
        })
    shifts.sort(key=lambda x: (x["share_chg_pp"] is None, -(x["share_chg_pp"] or 0)))
    blocked = [r[0] for r in con.execute(
        "SELECT source_id FROM sources WHERE source_id LIKE 'amc_%' AND status='blocked'")]
    return {
        "status": "partial",
        "amcs": amcs,
        "amc_count": len(amcs),
        "blocked_amcs": blocked,
        "prev": prev,
        "cur": cur,
        "total_prev_cr": round(totals[prev], 2),
        "total_cur_cr": round(totals[cur], 2),
        "shifts": shifts,
        "source_id": "amc_portfolios",
        "source_url": "https://www.amfiindia.com/online-center/portfolio-disclosure",
        "label": "ESTIMATED VALUE",
        "note": (
            f"Sector allocation is the sum of listed-equity market values in active schemes of "
            f"{len(amcs)} fund house(s) whose monthly portfolio files could be read "
            f"({', '.join(a['group'] for a in amcs)}). It is not an all-India AMFI sector aggregate. "
            "Index funds, ETFs and arbitrage funds are left out. A share shift can come from prices as well as trades."
            + (f" Blocked fund-house sites (not fetched): {', '.join(blocked)}." if blocked else "")
        ),
    }

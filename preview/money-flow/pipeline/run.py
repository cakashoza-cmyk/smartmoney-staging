#!/usr/bin/env python3
"""Build or refresh the Money Flow tab data. Usage:

  python3 pipeline/run.py [--db PATH] [--out DIR] [--skip-fetch] [--months 13]

Fetches official sources when possible, merges into caches, and writes data/moneyflow.json.
A failed source never wipes earlier cached rows. Missing figures stay null / insufficient data.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.build import assemble
from pipeline.extract_db import (
    amfi_from_db, deals_from_db, fiidii_from_db, mf_sector_from_db,
    nsdl_sector_from_db, open_db, shp_from_db,
)
from pipeline.fetchers import (
    fetch_amfi_month, fetch_nsdl_fpi_daily, fetch_nse_deals, fetch_nse_fiidii,
    fetch_nse_pit, fetch_nse_pledges, fetch_nse_sast,
)
from pipeline.http_util import Client
from pipeline.util import dump_json, load_json, month_end, today_ist


def _status(id_, name, publisher, url, status="unknown", **kw):
    row = {"id": id_, "name": name, "publisher": publisher, "url": url, "status": status}
    row.update(kw)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=None, help="Optional Smart Money SQLite (read-only)")
    ap.add_argument("--out", type=Path, default=ROOT / "data")
    ap.add_argument("--skip-fetch", action="store_true", help="Rebuild from caches and DB only")
    ap.add_argument("--months", type=int, default=13, help="NSDL daily history, in months")
    ap.add_argument("--pause", type=float, default=1.2)
    ap.add_argument("--pit-days", type=int, default=21)
    ap.add_argument("--pit-xml-budget", type=int, default=200)
    args = ap.parse_args(argv)

    out = args.out
    cache = out / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    client = Client(pause=args.pause)
    statuses: list[dict] = []

    fpi = load_json(cache / "fpi_daily.json", []) or []
    fiidii = load_json(cache / "fiidii_daily.json", []) or []
    deals = load_json(cache / "deals.json", []) or []
    sast = load_json(cache / "sast.json", []) or []
    pit = load_json(cache / "pit.json", {"filings": [], "trades": []}) or {"filings": [], "trades": []}
    pledges = load_json(cache / "pledges.json", {"snapshots": {}, "latest": None}) or {"snapshots": {}, "latest": None}
    amfi = load_json(cache / "amfi.json", []) or []
    sector = load_json(cache / "fpi_sector.json", []) or []
    shp = load_json(cache / "shp.json", {}) or {}
    mf_sector = load_json(cache / "mf_sector.json", {}) or {}

    # Optional DB seed (does not overwrite newer live rows for daily series)
    if args.db and args.db.exists():
        con = open_db(args.db)
        try:
            db_fii = fiidii_from_db(con)
            fiidii = _merge_date(db_fii, fiidii)
            db_amfi = amfi_from_db(con)
            amfi = _merge_amfi(db_amfi, amfi)
            db_sec = nsdl_sector_from_db(con)
            if db_sec:
                sector = db_sec if not sector else _merge_sector(db_sec, sector)
            db_deals = deals_from_db(con)
            deals = _merge_id(db_deals, deals)
            shp = shp_from_db(con)
            mf_sector = mf_sector_from_db(con)
            statuses.append(_status(
                "smartmoney_db", "Existing Smart Money official extracts (read-only)",
                "NSE / NSDL / AMFI via the project's public database asset",
                "https://github.com/cakashoza-cmyk/smartmoney/releases/tag/db",
                "working", as_of=None,
                notes=["Used only to seed series already ingested by the main pipeline. No tables are modified."],
            ))
        finally:
            con.close()
    else:
        statuses.append(_status(
            "smartmoney_db", "Existing Smart Money official extracts (read-only)",
            "NSE / NSDL / AMFI via the project's public database asset",
            "https://github.com/cakashoza-cmyk/smartmoney/releases/tag/db",
            "unavailable", notes=["No database was provided for this run."],
        ))

    if not args.skip_fetch:
        print("Fetching NSDL daily FPI…")
        fpi, st = fetch_nsdl_fpi_daily(client, fpi, months=args.months)
        statuses.append(st)
        dump_json(cache / "fpi_daily.json", fpi)
        print(f"  {st.get('status')} {st.get('coverage')} ({st.get('rows')} days)")

        print("Fetching NSE FII/DII…")
        fiidii, st = fetch_nse_fiidii(client, fiidii)
        statuses.append(st)
        dump_json(cache / "fiidii_daily.json", fiidii)
        print(f"  {st.get('status')} as of {st.get('as_of')} ({st.get('rows')} days)")

        print("Fetching NSE bulk/block deals…")
        deals, st = fetch_nse_deals(client, deals, days=14)
        statuses.append(st)
        dump_json(cache / "deals.json", deals)
        print(f"  {st.get('status')} {st.get('coverage')} ({st.get('rows')} rows)")

        print("Fetching NSE SAST Reg 29…")
        sast, st = fetch_nse_sast(client, sast, days=45)
        statuses.append(st)
        dump_json(cache / "sast.json", sast)
        print(f"  {st.get('status')} {st.get('rows')} disclosures")

        print("Fetching NSE PIT filings + XBRL…")
        pit, st = fetch_nse_pit(client, pit, days=args.pit_days, xml_budget=args.pit_xml_budget)
        statuses.append(st)
        dump_json(cache / "pit.json", pit)
        print(f"  {st.get('status')} {st.get('parsed_trades')} trades from {st.get('filings')} filings")

        print("Fetching NSE pledge book…")
        pledges, st = fetch_nse_pledges(client, pledges, days=30)
        statuses.append(st)
        dump_json(cache / "pledges.json", pledges)
        print(f"  {st.get('status')} as of {st.get('as_of')}")

        # AMFI: try the most recently ended month if missing
        try:
            t = today_ist()
            y, m = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
            per = month_end(y, m).isoformat()
            have = {r["period_end"] for r in amfi}
            if per not in have:
                print(f"Fetching AMFI month {per}…")
                rows, url = fetch_amfi_month(client, y, m)
                if rows:
                    amfi = _merge_amfi(amfi, rows)
                    statuses.append(_status("amfi_monthly", "AMFI monthly mutual fund industry data",
                                            "AMFI", url or "https://www.amfiindia.com/research-information/amfi-monthly",
                                            "working", as_of=per, rows=len(rows)))
                else:
                    statuses.append(_status("amfi_monthly", "AMFI monthly mutual fund industry data",
                                            "AMFI", "https://www.amfiindia.com/research-information/amfi-monthly",
                                            "working" if amfi else "unavailable",
                                            as_of=max((r["period_end"] for r in amfi), default=None),
                                            notes=[f"Workbook for {per} not yet available or not parsed."]))
            else:
                statuses.append(_status("amfi_monthly", "AMFI monthly mutual fund industry data",
                                        "AMFI", "https://www.amfiindia.com/research-information/amfi-monthly",
                                        "working", as_of=max(r["period_end"] for r in amfi)))
            dump_json(cache / "amfi.json", amfi)
        except Exception as e:  # noqa: BLE001
            statuses.append(_status("amfi_monthly", "AMFI monthly mutual fund industry data",
                                    "AMFI", "https://www.amfiindia.com/research-information/amfi-monthly",
                                    "working" if amfi else "blocked", notes=[str(e)],
                                    as_of=max((r["period_end"] for r in amfi), default=None)))
    else:
        # still record cache freshness
        statuses.extend([
            _status("nsdl_fpi_daily", "NSDL daily trends in FPI investments", "NSDL (for SEBI)",
                    "https://www.fpi.nsdl.co.in/web/Reports/Latest.aspx",
                    "working" if fpi else "unavailable",
                    as_of=fpi[-1]["date"] if fpi else None,
                    coverage=f"{fpi[0]['date']} to {fpi[-1]['date']}" if fpi else None, rows=len(fpi),
                    notes=["Skipped live fetch (--skip-fetch)."]),
            _status("nse_fiidii", "NSE provisional FII/DII cash-market flows", "NSE",
                    "https://www.nseindia.com/reports/fii-dii",
                    "working" if fiidii else "unavailable",
                    as_of=fiidii[-1]["date"] if fiidii else None, rows=len(fiidii)),
        ])

    # Always persist extracts
    if shp:
        dump_json(cache / "shp.json", {k: v for k, v in shp.items() if k != "rows"} | {"rows": shp.get("rows") or []})
    if mf_sector:
        dump_json(cache / "mf_sector.json", mf_sector)
    if sector:
        dump_json(cache / "fpi_sector.json", sector)
    if amfi:
        dump_json(cache / "amfi.json", amfi)
    dump_json(cache / "deals.json", deals)

    # Source notes for sector / shp if they came from the DB
    if sector and not any(s.get("id") == "nsdl_fpi_sector" for s in statuses):
        pe = max(r["period_end"] for r in sector)
        statuses.append(_status("nsdl_fpi_sector", "NSDL fortnightly sector-wise FPI investment",
                                "NSDL (for SEBI)",
                                "https://www.fpi.nsdl.co.in/web/Reports/FPI_Fortnightly_Selection.aspx",
                                "working", as_of=pe,
                                coverage=f"{min(r['period_end'] for r in sector)} to {pe}"))
    if shp.get("rows") and not any(s.get("id") == "nse_shp" for s in statuses):
        statuses.append(_status("nse_shp", "NSE quarterly shareholding patterns (XBRL), Nifty 500",
                                "NSE / listed companies",
                                "https://www.nseindia.com/companies-listing/corporate-filings-shareholding-pattern",
                                "working", as_of=max(shp.get("quarters_present") or [None]),
                                rows=shp.get("companies")))
    if mf_sector and not any(s.get("id") == "amc_portfolios" for s in statuses):
        statuses.append(_status("amc_portfolios", "AMC monthly scheme portfolios (parsed subset)",
                                "Each AMC, under SEBI portfolio disclosure",
                                "https://www.amfiindia.com/online-center/portfolio-disclosure",
                                mf_sector.get("status") or "insufficient_data",
                                as_of=mf_sector.get("cur"),
                                notes=[mf_sector.get("note") or mf_sector.get("reason")]))

    # Sources we tried and documented as unavailable
    statuses.append(_status(
        "bse_fiidii", "BSE FII/DII historical series", "BSE",
        "https://www.bseindia.com/markets/equity/EQReports/FiiDii.aspx",
        "blocked",
        notes=["BSE's public site now returns a JavaScript shell; the older FII/DII API returned HTML, not data. Not bypassed."],
    ))
    statuses.append(_status(
        "nse_fiidii_history", "NSE historical FII/DII API", "NSE",
        "https://www.nseindia.com/reports/fii-dii",
        "blocked",
        notes=["Public historical endpoints (/api/historicalOR/fiidiiTrade and /api/historical/fiidii-trading) returned 404 or 503. The latest-day API works and is used instead."],
    ))
    statuses.append(_status(
        "amfi_sector_aggregate", "AMFI all-India mutual-fund sector allocation", "AMFI",
        "https://www.amfiindia.com/research-information/amfi-monthly",
        "unavailable",
        notes=["AMFI's free monthly report is by scheme category (large-cap, small-cap, debt, etc.), not by equity sector. No free official all-India sector aggregate was found. Partial AMC-portfolio coverage is shown separately when available."],
    ))

    bundle = assemble(
        {"fpi_daily": fpi, "fiidii": fiidii, "amfi": amfi, "sector": sector,
         "shp": shp, "deals": deals, "sast": sast, "pit": pit,
         "pledges": pledges, "mf_sector": mf_sector},
        statuses,
    )
    dump_json(out / "moneyflow.json", bundle)
    # also a compact source list
    dump_json(out / "source_status.json", statuses)
    print("Wrote", out / "moneyflow.json")
    for ln in bundle["headline"]["lines"]:
        print(" •", ln)
    return 0


def _merge_date(a, b):
    m = {r["date"]: r for r in a if r.get("date")}
    for r in b:
        if r.get("date"):
            # prefer the incoming (usually live) row
            m[r["date"]] = {**m.get(r["date"], {}), **r}
    return [m[k] for k in sorted(m)]


def _merge_id(a, b):
    m = {r["id"]: r for r in a if r.get("id")}
    for r in b:
        if r.get("id"):
            m[r["id"]] = r
    return [m[k] for k in sorted(m, key=lambda i: (m[i].get("date") or "", i))]


def _merge_amfi(a, b):
    m = {(r["entity_id"], r["period_end"]): r for r in a}
    for r in b:
        m[(r["entity_id"], r["period_end"])] = r
    return list(m.values())


def _merge_sector(a, b):
    def k(r):
        return (r.get("industry_id"), r.get("metric"), r.get("period_end"), r.get("period_start"))
    m = {k(r): r for r in a}
    for r in b:
        m[k(r)] = r
    return list(m.values())


if __name__ == "__main__":
    raise SystemExit(main())

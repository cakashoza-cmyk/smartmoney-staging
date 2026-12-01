"""Assemble the public moneyflow.json bundle from caches. No LLM, no invented zeros."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from .headline import build_headline
from .util import inr_cr, iso_now, parse_date, today_ist, window_sum

DISCLAIMER = (
    "For educational and research purposes only; not investment advice; "
    "users must make their own decisions under their own registrations. "
    "Not a recommendation to buy, sell or hold any security. "
    "The author is not a SEBI-registered investment adviser or research analyst. "
    "Figures describe where disclosed money went; they are not a view on returns."
)

# Trading-day coverage needed before a window is treated as complete
WIN = {
    "1w":  {"days": 7,  "min_daily": 3,  "min_monthly": 1},
    "1m":  {"days": 30, "min_daily": 10, "min_monthly": 1},
    "3m":  {"days": 91, "min_daily": 30, "min_monthly": 3},
    "12m": {"days": 365,"min_daily": 150,"min_monthly": 10},
}


def daily_windows(series: list[dict], field: str, as_of=None) -> dict:
    if not series:
        return {k: {"value": None, "status": "insufficient_data", "observations": 0} for k in WIN}
    last = parse_date(series[-1].get("date"))
    as_of = as_of or last
    out = {}
    for name, spec in WIN.items():
        start = as_of - timedelta(days=spec["days"] - 1)
        out[name] = window_sum(series, field, start, as_of, spec["min_daily"])
    return out


def monthly_windows(rows: list[dict], entity_id: str, as_of_month: str | None) -> dict:
    """Sum net_inflow for one AMFI entity over 1/3/12 latest available months. All months must be present."""
    by = {}
    for r in rows:
        if r.get("entity_id") == entity_id and r.get("net_inflow_inr_cr") is not None:
            by[r["period_end"]] = r["net_inflow_inr_cr"]
    months = sorted(by)
    out = {}
    for name, n in (("1m", 1), ("3m", 3), ("12m", 12)):
        if not months:
            out[name] = {"value": None, "status": "insufficient_data", "observations": 0}
            continue
        want = months[-n:]
        if len(want) < n:
            out[name] = {"value": None, "status": "insufficient_data", "observations": len(want),
                         "min_required": n}
            continue
        # require contiguous months
        if not _contiguous(want):
            out[name] = {"value": None, "status": "insufficient_data", "observations": len(want),
                         "note": "months are not consecutive"}
            continue
        out[name] = {
            "value": round(sum(by[m] for m in want), 2),
            "status": "ok",
            "observations": n,
            "from": want[0],
            "to": want[-1],
        }
    return out


def _contiguous(months: list[str]) -> bool:
    ds = [parse_date(m) for m in months]
    if any(d is None for d in ds):
        return False
    for i in range(1, len(ds)):
        a, b = ds[i - 1], ds[i]
        gap = (b.year - a.year) * 12 + (b.month - a.month)
        if gap != 1:
            return False
    return True


def top_n(rows, key, n=8, reverse=True, require=None):
    xs = [r for r in rows if r.get(key) is not None]
    if require:
        xs = [r for r in xs if require(r)]
    xs = sorted(xs, key=lambda r: r[key], reverse=reverse)
    return xs[:n]


def nse_week_combo(series: list[dict]) -> dict:
    """Special window that needs both FII and DII nets."""
    wins = {}
    for name, field in (("fii", "fii_net"), ("dii", "dii_net")):
        wins[name] = daily_windows(series, field)
    out = {"available_days": len(series), "last": series[-1]["date"] if series else None, "fii": wins["fii"], "dii": wins["dii"]}
    # combined 1w if both ok
    f, d = wins["fii"]["1w"], wins["dii"]["1w"]
    if f.get("status") == "ok" and d.get("status") == "ok":
        out["1w"] = {"status": "ok", "fii_net": f["value"], "dii_net": d["value"],
                     "observations": min(f["observations"], d["observations"]),
                     "last": f.get("last"), "end": f.get("end")}
    else:
        out["1w"] = {"status": "insufficient_data"}
    return out


def amfi_latest_equity(rows: list[dict]) -> dict:
    if not rows:
        return {}
    latest = max(r["period_end"] for r in rows)
    recs = [r for r in rows if r["period_end"] == latest]
    def by_id(*ids):
        for i in ids:
            for r in recs:
                if r.get("entity_id") == i and r.get("net_inflow_inr_cr") is not None:
                    return r["net_inflow_inr_cr"]
        return None
    # Open-ended equity schemes only (AMFI "Equity schemes"), not ETFs or "growth/equity oriented" footnotes.
    equity = [r for r in recs if str(r.get("entity_id") or "").startswith("amfi_equity_schemes__")
              and r.get("net_inflow_inr_cr") is not None]
    equity_sum = round(sum(r["net_inflow_inr_cr"] for r in equity), 2) if equity else None
    return {
        "period": latest,
        "equity_open_ended": equity_sum,
        "small_cap": by_id("amfi_equity_schemes__small_cap_fund"),
        "mid_cap": by_id("amfi_equity_schemes__mid_cap_fund"),
        "large_cap": by_id("amfi_equity_schemes__large_cap_fund"),
        "flexi_cap": by_id("amfi_equity_schemes__flexi_cap_fund"),
        "grand_total": by_id("amfi_grand_total"),
    }


def latest_sector_fortnight(rows: list[dict]) -> dict:
    eq = [r for r in rows if r.get("metric") == "fpi_net_equity_inr_cr" and r.get("value") is not None]
    if not eq:
        return {}
    # skip totals
    def is_total(r):
        i = (r.get("industry_id") or "") + (r.get("industry") or "")
        return "grand" in i.lower() or i.lower() in {"total", "others"} or r.get("industry_id") in {"total", "grand_total"}
    latest_end = max(r["period_end"] for r in eq)
    cur = [r for r in eq if r["period_end"] == latest_end and not is_total(r)]
    if not cur:
        return {"period_end": latest_end}
    top_in = max(cur, key=lambda r: r["value"])
    top_out = min(cur, key=lambda r: r["value"])
    start = next((r.get("period_start") for r in cur if r.get("period_start")), None)
    return {
        "period_start": start,
        "period_end": latest_end,
        "top_in": {"industry": top_in.get("industry") or top_in["industry_id"], "industry_id": top_in["industry_id"], "value": top_in["value"],
                   "source_url": top_in.get("source_url")},
        "top_out": {"industry": top_out.get("industry") or top_out["industry_id"], "industry_id": top_out["industry_id"], "value": top_out["value"],
                    "source_url": top_out.get("source_url")},
        "flows": sorted(
            [{"industry_id": r["industry_id"], "industry": r.get("industry"), "value": r["value"],
              "period_start": r.get("period_start"), "period_end": r["period_end"], "source_url": r.get("source_url"),
              "label": r.get("label")} for r in cur],
            key=lambda x: -(x["value"] or 0),
        ),
    }


def pit_clusters(trades: list[dict], window_days: int = 14, min_people: int = 3) -> list[dict]:
    # several unique people on the BUY side of the same symbol in a short window
    by_sym: dict[str, list] = defaultdict(list)
    for t in trades:
        if t.get("side") != "BUY" or not t.get("symbol"):
            continue
        d = parse_date(t.get("trade_from") or t.get("filing_date"))
        if not d:
            continue
        by_sym[t["symbol"]].append((d, t))
    out = []
    for sym, items in by_sym.items():
        items.sort(key=lambda x: x[0])
        # sliding
        for i, (d0, _) in enumerate(items):
            group = [t for d, t in items if d0 <= d <= d0 + timedelta(days=window_days)]
            people = sorted({t.get("person") for t in group if t.get("person")})
            if len(people) >= min_people:
                value = sum(t["value_inr_cr"] or 0 for t in group if t.get("value_inr_cr") is not None)
                out.append({
                    "symbol": sym,
                    "company": next((t.get("company") for t in group if t.get("company")), sym),
                    "people": people,
                    "filings": len(group),
                    "from": min(t.get("trade_from") or "" for t in group),
                    "to": max(t.get("trade_to") or t.get("trade_from") or "" for t in group),
                    "value_inr_cr": round(value, 4) if any(t.get("value_inr_cr") is not None for t in group) else None,
                    "note": f"{len(people)} different people reported buying in a {window_days}-day window.",
                })
                break
    out.sort(key=lambda r: (-(r["filings"]), r["symbol"]))
    return out[:15]


def pledge_changes(snapshots: dict) -> dict:
    keys = sorted(snapshots or {})
    if not keys:
        return {"status": "insufficient_data", "rising": [], "falling": [], "largest": []}
    latest = keys[-1]
    cur = { (r.get("company") or "").strip(): r for r in snapshots[latest] }
    largest = sorted(
        [r for r in cur.values() if r.get("pct_shares_pledged") is not None],
        key=lambda r: r["pct_shares_pledged"], reverse=True,
    )[:12]
    if len(keys) < 2:
        return {"status": "insufficient_data", "as_of": latest, "prev": None,
                "note": "Only one pledge snapshot is on file, so a rise or fall cannot be stated.",
                "rising": [], "falling": [], "largest": _pledge_view(largest)}
    prev_k = keys[-2]
    prev = { (r.get("company") or "").strip(): r for r in snapshots[prev_k] }
    rising, falling = [], []
    for name, r in cur.items():
        p = prev.get(name)
        if not p or r.get("pct_shares_pledged") is None or p.get("pct_shares_pledged") is None:
            continue
        ch = round(r["pct_shares_pledged"] - p["pct_shares_pledged"], 3)
        item = {**_pledge_view([r])[0], "prev_pct": p["pct_shares_pledged"], "chg_pp": ch, "prev_as_of": prev_k}
        if ch > 0.1:  # more than 0.1 pp
            rising.append(item)
        elif ch < -0.1:
            falling.append(item)
    rising.sort(key=lambda x: -x["chg_pp"])
    falling.sort(key=lambda x: x["chg_pp"])
    return {"status": "ok", "as_of": latest, "prev": prev_k,
            "rising": rising[:12], "falling": falling[:12], "largest": _pledge_view(largest)}


def _pledge_view(rows):
    out = []
    for r in rows:
        out.append({
            "company": r.get("company"),
            "date": r.get("date") or r.get("broadcast"),
            "pct_shares_pledged": r.get("pct_shares_pledged"),
            "num_shares_pledged": r.get("num_shares_pledged"),
            "pct_promoter_holding": r.get("pct_promoter_holding"),
            "shp_as_of": r.get("shp_as_of"),
            "source_url": r.get("source_url"),
            "label": r.get("label"),
        })
    return out


def slim_trade(t):
    return {
        "symbol": t.get("symbol"), "company": t.get("company"), "person": t.get("person"),
        "category": t.get("category"), "side": t.get("side"), "txn_type": t.get("txn_type"),
        "quantity": t.get("quantity"), "value_inr_cr": t.get("value_inr_cr"),
        "mode": t.get("mode"), "trade_from": t.get("trade_from"), "trade_to": t.get("trade_to"),
        "filing_date": t.get("filing_date"), "source_url": t.get("source_url"), "label": t.get("label"),
    }


def slim_sast(t):
    return {
        "symbol": t.get("symbol"), "company": t.get("company"), "person": t.get("person"),
        "promoter": t.get("promoter"), "kind": t.get("kind"), "mode": t.get("mode"),
        "reg_type": t.get("reg_type"), "date": t.get("date"), "period": t.get("period"),
        "shares_acq": t.get("shares_acq"), "shares_sale": t.get("shares_sale"),
        "pct_acq": t.get("pct_acq"), "pct_sale": t.get("pct_sale"), "pct_after": t.get("pct_after"),
        "attachment": t.get("attachment"), "source_url": t.get("source_url"), "label": t.get("label"),
    }


def slim_deal(d):
    return {k: d.get(k) for k in
            ("date", "symbol", "name", "client", "group", "side", "quantity", "price",
             "amount_inr_cr", "kind", "source_url", "label")}


def slim_shp(r):
    return {k: r.get(k) for k in
            ("symbol", "name", "industry_id", "period", "prev_period",
             "promoter_pct", "promoter_chg_pp", "fii_pct", "fii_chg_pp",
             "dii_pct", "dii_chg_pp", "mf_pct", "mf_chg_pp",
             "public_pct", "public_chg_pp", "source_url", "label")}


def assemble(data: dict, source_status: list[dict]) -> dict:
    fpi = data.get("fpi_daily") or []
    nse = data.get("fiidii") or []
    amfi = data.get("amfi") or []
    sector = data.get("sector") or []
    shp = data.get("shp") or {"rows": []}
    deals = data.get("deals") or []
    sast = data.get("sast") or []
    pit = data.get("pit") or {"filings": [], "trades": []}
    pledges = data.get("pledges") or {}
    mf_sec = data.get("mf_sector") or {"status": "insufficient_data", "shifts": []}

    fpi_w = daily_windows(fpi, "equity_net")
    nse_w = nse_week_combo(nse)
    amfi_eq = amfi_latest_equity(amfi)
    sector_latest = latest_sector_fortnight(sector)
    as_of = (fpi[-1]["date"] if fpi else None) or (nse[-1]["date"] if nse else None) or today_ist().isoformat()

    headline = build_headline({
        "as_of": as_of,
        "fpi_windows": fpi_w,
        "nse_windows": nse_w,
        "amfi_latest": amfi_eq,
        "sector_latest": sector_latest,
    })

    # AMFI category table for latest month + windows for key entities
    amfi_months = sorted({r["period_end"] for r in amfi})
    latest_m = amfi_months[-1] if amfi_months else None
    amfi_latest_rows = [r for r in amfi if r["period_end"] == latest_m]
    key_entities = [
        "amfi_grand_total",
        "amfi_equity_schemes__small_cap_fund",
        "amfi_equity_schemes__mid_cap_fund",
        "amfi_equity_schemes__large_cap_fund",
        "amfi_equity_schemes__flexi_cap_fund",
        "amfi_equity_schemes__multi_cap_fund",
        "amfi_equity_schemes__elss_tax_saver_fund",
        "amfi_exchange_traded_funds_etfs__equity_etf",
        "amfi_exchange_traded_funds_etfs__gold_etf",
        "amfi_hybrid_schemes__arbitrage_fund",
        "amfi_debt_schemes__liquid_fund",
    ]
    # also include whatever equity scheme rows exist
    amfi_windows = {}
    for eid in {r["entity_id"] for r in amfi}:
        if eid in key_entities or (eid.startswith("amfi_equity_schemes__")):
            amfi_windows[eid] = {
                "name": next((r["name"] for r in amfi if r["entity_id"] == eid), eid),
                "section": next((r.get("section") for r in amfi if r["entity_id"] == eid), None),
                "windows": monthly_windows(amfi, eid, latest_m),
            }

    # SHP highlights
    shp_rows = shp.get("rows") or []
    holders = ["promoter", "fii", "dii", "mf", "public"]
    shp_hi = {}
    for h in holders:
        k = f"{h}_chg_pp"
        shp_hi[h] = {
            "increases": [slim_shp(r) for r in top_n(shp_rows, k, 8, True)],
            "decreases": [slim_shp(r) for r in top_n(shp_rows, k, 8, False)],
        }

    # Deals: last 30 days highlights
    deal_cut = (parse_date(as_of) or today_ist()) - timedelta(days=30)
    recent_deals = [d for d in deals if parse_date(d.get("date")) and parse_date(d["date"]) >= deal_cut]
    buys = top_n([d for d in recent_deals if d.get("side") == "BUY"], "amount_inr_cr", 12)
    sells = top_n([d for d in recent_deals if d.get("side") == "SELL"], "amount_inr_cr", 12)

    trades = pit.get("trades") or []
    pit_buys = top_n([t for t in trades if t.get("side") == "BUY"], "value_inr_cr", 12)
    pit_sells = top_n([t for t in trades if t.get("side") == "SELL"], "value_inr_cr", 12)

    sast_acq = [s for s in sast if (s.get("kind") or "").lower().startswith("acq")]
    sast_sale = [s for s in sast if (s.get("kind") or "").lower().startswith("sale") or (s.get("kind") or "").lower().startswith("dilut")]
    # promoter cluster: several promoter acquisitions same symbol
    sast_clusters = pit_clusters([
        {"symbol": s.get("symbol"), "company": s.get("company"), "person": s.get("person"),
         "side": "BUY" if (s.get("kind") or "").lower().startswith("acq") else None,
         "trade_from": s.get("date"), "value_inr_cr": None,
         "filing_date": s.get("date")}
        for s in sast if s.get("promoter") is True
    ], window_days=21, min_people=3)

    auc_latest = {}
    auc_rows = [r for r in sector if r.get("metric") == "fpi_auc_equity_inr_cr"]
    if auc_rows:
        ae = max(r["period_end"] for r in auc_rows)
        auc_latest = {
            "as_of": ae,
            "rows": [{"industry_id": r["industry_id"], "industry": r.get("industry"), "value": r["value"],
                      "source_url": r.get("source_url"), "label": r.get("label")}
                     for r in auc_rows if r["period_end"] == ae],
        }

    # compact daily series for sparklines (last 12 months)
    fpi_spark = [{"date": r["date"], "equity_net": r.get("equity_net"), "debt_net": r.get("debt_net")}
                 for r in fpi]
    nse_spark = [{"date": r["date"], "fii_net": r.get("fii_net"), "dii_net": r.get("dii_net")}
                 for r in nse]

    return {
        "meta": {
            "generated_at": iso_now(),
            "timezone": "Asia/Calcutta",
            "disclaimer": DISCLAIMER,
            "universe": {
                "shp": shp.get("universe") or "Nifty 500",
                "shp_companies": shp.get("companies"),
                "shp_nifty500_listed": shp.get("nifty500_listed"),
                "shp_quarters": shp.get("quarters_present"),
            },
        },
        "headline": headline,
        "sources": source_status,
        "investor_type": {
            "fpi_nsdl": {
                "title": "FPI confirmed flows (NSDL daily)",
                "unit": "INR crore",
                "note": "NSDL dates each entry by the day it reports it. Custodians report a session's FPI trades on the next working day, so a reporting date is usually the previous trading day. Equity net is the Equity sub-total (stock exchange plus primary market). This series is not the same as NSE's provisional FII/DII cash-market figures.",
                "source_url": "https://www.fpi.nsdl.co.in/web/Reports/Latest.aspx",
                "archive_url": "https://www.fpi.nsdl.co.in/web/Reports/Archive.aspx",
                "label": "VERIFIED FACT",
                "series": fpi_spark,
                "windows": fpi_w,
                "as_of": fpi[-1]["date"] if fpi else None,
                "coverage": f"{fpi[0]['date']} to {fpi[-1]['date']}" if fpi else None,
            },
            "fiidii_nse": {
                "title": "FII and DII provisional cash-market flows (NSE)",
                "unit": "INR crore",
                "note": "Provisional, cash market only. NSE's public API returns the latest session; history here is whatever the pipeline has accumulated plus any earlier days already stored. Windows with too few sessions are marked insufficient data, not zero. NSDL figures above are the confirmed FPI series.",
                "source_url": "https://www.nseindia.com/reports/fii-dii",
                "label": "VERIFIED FACT",
                "series": nse_spark,
                "windows": nse_w,
                "as_of": nse[-1]["date"] if nse else None,
                "coverage": f"{nse[0]['date']} to {nse[-1]['date']}" if nse else None,
            },
            "amfi": {
                "title": "Mutual fund net inflows by scheme category (AMFI monthly)",
                "unit": "INR crore",
                "note": "Official AMFI monthly reports, by scheme category, not by stock-market sector. A month is included only when the official workbook was parsed.",
                "source_url": "https://www.amfiindia.com/research-information/amfi-monthly",
                "label": "VERIFIED FACT",
                "latest_month": latest_m,
                "latest_rows": [
                    {"entity_id": r["entity_id"], "section": r.get("section"), "name": r.get("name"),
                     "net_inflow_inr_cr": r.get("net_inflow_inr_cr"), "aum_inr_cr": r.get("aum_inr_cr"),
                     "source_url": r.get("source_url"), "label": r.get("label")}
                    for r in sorted(amfi_latest_rows, key=lambda x: (x.get("section") or "", x.get("name") or ""))
                ],
                "windows_by_category": amfi_windows,
                "latest_equity_summary": amfi_eq,
                "coverage": f"{amfi_months[0]} to {amfi_months[-1]}" if amfi_months else None,
            },
        },
        "sector": {
            "fpi_fortnightly": {
                "title": "FPI net equity investment by sector (NSDL fortnightly)",
                "unit": "INR crore",
                "note": "Official NSDL fortnightly sector-wise FPI investment. Net investment includes primary market and secondary trades. Assets under custody also move with prices, so an AUC change is not a flow.",
                "source_url": "https://www.fpi.nsdl.co.in/web/Reports/FPI_Fortnightly_Selection.aspx",
                "label": "VERIFIED FACT",
                "latest": sector_latest,
                "auc": auc_latest,
                "coverage": (
                    f"{min(r['period_end'] for r in sector)} to {max(r['period_end'] for r in sector)}"
                    if sector else None
                ),
            },
            "mf_allocation": mf_sec if mf_sec.get("status") in {"partial", "ok"} else {
                "status": "insufficient_data" if not mf_sec else mf_sec.get("status", "insufficient_data"),
                "reason": mf_sec.get("reason") or mf_sec.get("note") or (
                    "An all-India AMFI sector-wise mutual-fund aggregate is not published as a free official file. "
                    "A partial picture can be built from AMC monthly portfolio disclosures when those files have been parsed."
                ),
                "shifts": mf_sec.get("shifts") or [],
                "amcs": mf_sec.get("amcs") or [],
                "note": mf_sec.get("note"),
            },
        },
        "stocks": {
            "shp": {
                "title": "Quarterly shareholding-pattern changes (Nifty 500)",
                "note": shp.get("note"),
                "universe": shp.get("universe"),
                "companies": shp.get("companies"),
                "quarters": shp.get("quarters_present"),
                "source_url": "https://www.nseindia.com/companies-listing/corporate-filings-shareholding-pattern",
                "label": "VERIFIED FACT",
                "highlights": shp_hi,
            },
            "deals": {
                "title": "Bulk and block deals (NSE)",
                "note": "Only trades reported as bulk (about 0.5% of shares) or in the block window. Many names are brokers or proprietary desks. Window: last 30 days from the as-of date.",
                "source_url": "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
                "label": "VERIFIED FACT",
                "from": deal_cut.isoformat(),
                "to": as_of,
                "count": len(recent_deals),
                "top_buys": [slim_deal(d) for d in buys],
                "top_sells": [slim_deal(d) for d in sells],
                "coverage_all": (f"{min(d['date'] for d in deals if d.get('date'))} to {max(d['date'] for d in deals if d.get('date'))}" if deals else None),
            },
        },
        "insider": {
            "pit": {
                "title": "Insider (PIT) reported purchases and sales",
                "note": "SEBI PIT Regulation 7(2) filings on NSE. Quantities and values come from each filing's official XBRL, not from an AI summary. A cluster means several different people reported buying the same company in a short window; it is not a recommendation.",
                "source_url": "https://www.nseindia.com/companies-listing/corporate-filings-insider-trading",
                "label": "REPORTED ANNOUNCEMENT",
                "filings_listed": len(pit.get("filings") or []),
                "trades_parsed": len(trades),
                "top_buys": [slim_trade(t) for t in pit_buys],
                "top_sells": [slim_trade(t) for t in pit_sells],
                "clusters": pit_clusters(trades),
            },
            "sast": {
                "title": "Substantial acquisition and sale (SAST Regulation 29)",
                "note": "Exchange disclosures under SAST Regulation 29. Percentages and share counts are as filed.",
                "source_url": "https://www.nseindia.com/companies-listing/corporate-filings-regulation-29",
                "label": "REPORTED ANNOUNCEMENT",
                "count": len(sast),
                "recent_acquisitions": [slim_sast(s) for s in sast_acq[:15]],
                "recent_sales": [slim_sast(s) for s in sast_sale[:15]],
                "promoter_clusters": sast_clusters,
            },
            "pledges": {
                "title": "Promoter pledged-share positions",
                "note": "NSE Regulation 31 pledged-share book. This public API returns current positions, not a labelled creation/release log. A rise or fall is shown only when two snapshots can be compared. One snapshot alone is insufficient data, not zero change.",
                "source_url": "https://www.nseindia.com/companies-listing/corporate-filings-regulation-31",
                "label": "REPORTED ANNOUNCEMENT",
                **pledge_changes(pledges.get("snapshots") or {}),
            },
        },
        "analyst_notes": {
            "label": "Analyst notes — separate from reported data",
            "note": "Any comment here is an analyst's reading. It is kept apart from the official figures above and is not a buy, sell or target call.",
            "notes": [],
        },
    }

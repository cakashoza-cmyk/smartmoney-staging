"""Live official fetches. Failures are recorded; earlier cached rows are never wiped."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, timedelta
from pathlib import Path

from bs4 import BeautifulSoup
from lxml import html as lhtml

from .http_util import Client, FetchError
from .parse_nsdl_daily import parse_fpi_table
from .parse_pit_xml import parse_pit_xml
from .util import iso, load_json, merge_by_key, month_end, months_back, now_ist, num, parse_date, today_ist

NSDL_LATEST = "https://www.fpi.nsdl.co.in/web/Reports/Latest.aspx"
NSDL_ARCHIVE = "https://www.fpi.nsdl.co.in/web/Reports/Archive.aspx"
NSDL_SECTOR_SEL = "https://www.fpi.nsdl.co.in/web/Reports/FPI_Fortnightly_Selection.aspx"
NSDL_SECTOR_BASE = "https://www.fpi.nsdl.co.in/web/StaticReports/Fortnightly_Sector_wise_FII_Investment_Data/"
NSE_FIIDII = "https://www.nseindia.com/api/fiidiiTradeReact"
NSE_FIIDII_PAGE = "https://www.nseindia.com/reports/fii-dii"
NSE_DEALS = "https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?optionType={t}&from={a}&to={b}&csv=true"
NSE_DEALS_PAGE = "https://www.nseindia.com/report-detail/display-bulk-and-block-deals"
NSE_SAST = "https://www.nseindia.com/api/corporate-sast-reg29?index=equities&from_date={a}&to_date={b}"
NSE_SAST_PAGE = "https://www.nseindia.com/companies-listing/corporate-filings-regulation-29"
NSE_PIT = "https://www.nseindia.com/api/corporates-pit-gg?index=equities&from_date={a}&to_date={b}"
NSE_PIT_PAGE = "https://www.nseindia.com/companies-listing/corporate-filings-insider-trading"
NSE_PLEDGE = "https://www.nseindia.com/api/corporate-pledgedata?index=equities&from_date={a}&to_date={b}"
NSE_PLEDGE_PAGE = "https://www.nseindia.com/companies-listing/corporate-filings-regulation-31"
AMFI_XLS = "https://portal.amfiindia.com/spages/am{mon}{year}repo.xls"
AMFI_PAGE = "https://www.amfiindia.com/research-information/amfi-monthly"
MON3 = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def hidden_fields(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    return {inp.get("name"): (inp.get("value") or "") for inp in soup.find_all("input") if inp.get("name")}


# ---------- NSDL daily FPI ----------
def fetch_nsdl_latest(client: Client) -> list[dict]:
    r = client.get(NSDL_LATEST, timeout=40)
    rows = parse_fpi_table(r.content)
    for rec in rows:
        rec["source_url"] = NSDL_LATEST
    return rows


def fetch_nsdl_archive_month(client: Client, as_of: date) -> list[dict]:
    """'To Date' = last day of a month returns that month's daily rows (official archive)."""
    r = client.get(NSDL_ARCHIVE, timeout=40)
    data = hidden_fields(r.text)
    stamp = as_of.strftime("%d-%b-%Y")  # e.g. 31-Oct-2026
    data["hdnDate"] = stamp
    data["txtDate"] = stamp
    data["__EVENTTARGET"] = "btnSubmit1"
    data["__EVENTARGUMENT"] = ""
    r2 = client.post(NSDL_ARCHIVE, data, headers={
        "Referer": NSDL_ARCHIVE,
        "Content-Type": "application/x-www-form-urlencoded",
    }, timeout=60)
    rows = parse_fpi_table(r2.content)
    for rec in rows:
        rec["source_url"] = NSDL_ARCHIVE
        rec["archive_to_date"] = as_of.isoformat()
    return rows


def fetch_nsdl_fpi_daily(client: Client, cache: list[dict], months: int = 13) -> tuple[list[dict], dict]:
    status = {"id": "nsdl_fpi_daily", "name": "NSDL daily trends in FPI investments",
              "publisher": "NSDL (for SEBI)", "url": NSDL_LATEST, "status": "unknown", "notes": []}
    have = {r["date"] for r in cache if r.get("date")}
    new_rows: list[dict] = []
    try:
        latest = fetch_nsdl_latest(client)
        new_rows.extend(latest)
        status["latest_attempt_ok"] = True
    except Exception as e:  # noqa: BLE001
        status["notes"].append(f"Latest page failed: {e}")
        status["latest_attempt_ok"] = False

    # Months to backfill: any month in the window with fewer than 8 cached trading days
    today = today_ist()
    needed = []
    for me in months_back(today, months):
        month_prefix = me.isoformat()[:7]
        n = sum(1 for d in have if d.startswith(month_prefix))
        # always refresh current and previous month; older months only if thin
        if me >= month_end(today.year if today.month > 1 else today.year - 1,
                           today.month - 1 if today.month > 1 else 12) or n < 8:
            needed.append(me)

    ok = 0
    for me in needed:
        try:
            rows = fetch_nsdl_archive_month(client, me)
            new_rows.extend(rows)
            ok += 1
        except Exception as e:  # noqa: BLE001
            status["notes"].append(f"Archive {me} failed: {e}")

    merged = merge_by_key(cache, new_rows, "date")
    status["status"] = "working" if merged else "blocked"
    status["as_of"] = merged[-1]["date"] if merged else None
    status["coverage"] = f"{merged[0]['date']} to {merged[-1]['date']}" if merged else None
    status["rows"] = len(merged)
    status["months_fetched"] = ok
    return merged, status


# ---------- NSE FII/DII (latest day only) ----------
def fetch_nse_fiidii(client: Client, cache: list[dict]) -> tuple[list[dict], dict]:
    status = {"id": "nse_fiidii", "name": "NSE provisional FII/DII cash-market flows",
              "publisher": "NSE", "url": NSE_FIIDII_PAGE, "status": "unknown",
              "notes": ["NSE publishes only the latest session via this public API; history is accumulated run by run."]}
    try:
        r = client.nse_get(NSE_FIIDII, NSE_FIIDII_PAGE, timeout=40)
        data = r.json()
        rec: dict = {}
        for row in data:
            cat = (row.get("category") or "").upper()
            d = iso(parse_date(row.get("date")))
            if not d:
                continue
            rec.setdefault("date", d)
            key = "fii" if cat.startswith("FII") or cat.startswith("FPI") else "dii" if "DII" in cat else None
            if not key:
                continue
            rec[f"{key}_buy"] = num(row.get("buyValue"))
            rec[f"{key}_sell"] = num(row.get("sellValue"))
            rec[f"{key}_net"] = num(row.get("netValue"))
        if not rec.get("date"):
            raise ValueError("no FII/DII rows in payload")
        rec["source_id"] = "nse_fiidii"
        rec["source_url"] = NSE_FIIDII_PAGE
        rec["label"] = "VERIFIED FACT"
        merged = merge_by_key(cache, [rec], "date")
        status.update(status_ok := {"status": "working", "as_of": rec["date"], "rows": len(merged),
                                    "coverage": f"{merged[0]['date']} to {merged[-1]['date']}"})
        return merged, status
    except Exception as e:  # noqa: BLE001
        status["status"] = "blocked" if cache else "blocked"
        status["notes"].append(f"Fetch failed: {e}")
        status["as_of"] = cache[-1]["date"] if cache else None
        status["coverage"] = f"{cache[0]['date']} to {cache[-1]['date']}" if cache else None
        status["rows"] = len(cache)
        return cache, status


# ---------- NSE bulk / block deals ----------
def fetch_nse_deals(client: Client, cache: list[dict], days: int = 14) -> tuple[list[dict], dict]:
    status = {"id": "nse_deals", "name": "NSE bulk and block deals",
              "publisher": "NSE", "url": NSE_DEALS_PAGE, "status": "unknown", "notes": []}
    end = today_ist()
    start = end - timedelta(days=days)
    new = []
    errors = 0
    s = start
    try:
        client.warm_nse()
        while s <= end:
            e = min(s + timedelta(days=6), end)
            for kind, opt in (("bulk", "bulk_deals"), ("block", "block_deals")):
                url = NSE_DEALS.format(t=opt, a=s.strftime("%d-%m-%Y"), b=e.strftime("%d-%m-%Y"))
                try:
                    r = client.nse_get(url, NSE_DEALS_PAGE, timeout=40,
                                       headers={"Referer": NSE_DEALS_PAGE, "Accept": "*/*"})
                    txt = r.content.decode("utf-8-sig", "ignore")
                    rd = list(csv.reader(io.StringIO(txt)))
                    if not rd:
                        continue
                    hdr = [c.strip().lower() for c in rd[0]]
                    if "symbol" not in hdr:
                        continue
                    ix = {k: hdr.index(k) for k in hdr}
                    for row in rd[1:]:
                        if len(row) < 6:
                            continue
                        dt = iso(parse_date(row[ix["date"]].strip())) if "date" in ix else None
                        if not dt:
                            continue
                        qty = num(row[ix.get("quantity traded", 0)])
                        px = num(row[ix.get("trade price / wght. avg. price", 0)])
                        side = row[ix.get("buy / sell", 0)].strip().upper()
                        rec = {
                            "id": f"{dt}|{row[ix['symbol']].strip()}|{row[ix.get('client name', 0)].strip()}|{side}|{qty}|{px}|{kind}",
                            "date": dt,
                            "symbol": row[ix["symbol"]].strip(),
                            "name": row[ix.get("security name", 0)].strip() if "security name" in ix else None,
                            "client": row[ix.get("client name", 0)].strip() if "client name" in ix else None,
                            "side": side,
                            "quantity": qty,
                            "price": px,
                            "amount_inr_cr": round(qty * px / 1e7, 4) if qty and px else None,
                            "kind": kind,
                            "source_id": "nse_deals",
                            "source_url": NSE_DEALS_PAGE,
                            "label": "VERIFIED FACT",
                        }
                        new.append(rec)
                except Exception as e:  # noqa: BLE001
                    errors += 1
                    status["notes"].append(f"{kind} {s}..{e}: {e}")
            s = e + timedelta(days=1)
        merged = merge_by_key(cache, new, "id")
        # keep last 400 days in the cache to bound size
        cut = (today_ist() - timedelta(days=400)).isoformat()
        merged = [r for r in merged if r.get("date") and r["date"] >= cut]
        dates = [r["date"] for r in merged]
        status["status"] = "working" if new or cache else "blocked"
        if errors and not new and not cache:
            status["status"] = "blocked"
        status["as_of"] = max(dates) if dates else None
        status["coverage"] = f"{min(dates)} to {max(dates)}" if dates else None
        status["rows"] = len(merged)
        return merged, status
    except Exception as e:  # noqa: BLE001
        status["status"] = "blocked"
        status["notes"].append(str(e))
        return cache, status


# ---------- SAST Reg 29 ----------
def fetch_nse_sast(client: Client, cache: list[dict], days: int = 45) -> tuple[list[dict], dict]:
    status = {"id": "nse_sast_reg29", "name": "NSE SAST Regulation 29 disclosures",
              "publisher": "NSE", "url": NSE_SAST_PAGE, "status": "unknown", "notes": []}
    end = today_ist()
    start = end - timedelta(days=days)
    new = []
    try:
        url = NSE_SAST.format(a=start.strftime("%d-%m-%Y"), b=end.strftime("%d-%m-%Y"))
        r = client.nse_get(url, NSE_SAST_PAGE, timeout=50)
        payload = r.json()
        for row in payload.get("data") or []:
            rec = {
                "id": str(row.get("application_no") or "") + "|" + str(row.get("symbol") or "") + "|" + str(row.get("sysTime") or ""),
                "symbol": row.get("symbol"),
                "company": row.get("company"),
                "person": row.get("acquirerName"),
                "promoter": True if str(row.get("promoterType") or "").upper() in {"Y", "YES"} else (
                    False if str(row.get("promoterType") or "").upper() in {"N", "NO"} else None),
                "reg_type": row.get("regType"),
                "kind": row.get("acqSaleType"),  # Acquisition / Sale
                "mode": row.get("acquisitionMode"),
                "instrument": row.get("acqType"),
                "period": row.get("acquirerDate"),
                "filed_at": row.get("sysTime") or row.get("time") or row.get("timestamp"),
                "shares_acq": num(row.get("noOfShareAcq")),
                "shares_sale": num(row.get("noOfShareSale")),
                "shares_after": num(row.get("noOfShareAft")),
                "pct_acq": num(row.get("totAcqShare")),
                "pct_sale": num(row.get("totSaleShare")),
                "pct_after": num(row.get("totAftShare")),
                "attachment": row.get("attachement"),
                "source_id": "nse_sast_reg29",
                "source_url": NSE_SAST_PAGE,
                "label": "REPORTED ANNOUNCEMENT",
            }
            rec["date"] = iso(parse_date(str(rec["filed_at"]).split()[0] if rec["filed_at"] else None))
            new.append(rec)
        merged = merge_by_key(cache, new, "id")
        cut = (today_ist() - timedelta(days=180)).isoformat()
        merged = [r for r in merged if (r.get("date") or "9999") >= cut]
        dates = [r["date"] for r in merged if r.get("date")]
        status.update({"status": "working", "as_of": max(dates) if dates else None,
                       "coverage": f"{min(dates)} to {max(dates)}" if dates else None, "rows": len(merged)})
        return merged, status
    except Exception as e:  # noqa: BLE001
        status["status"] = "blocked"
        status["notes"].append(str(e))
        dates = [r.get("date") for r in cache if r.get("date")]
        status["as_of"] = max(dates) if dates else None
        status["rows"] = len(cache)
        return cache, status


# ---------- PIT list + XBRL ----------
def fetch_nse_pit(client: Client, cache: dict, days: int = 21, xml_budget: int = 250) -> tuple[dict, dict]:
    """cache = {filings: [], trades: []} keyed in a dict."""
    status = {"id": "nse_pit", "name": "NSE PIT (insider) Regulation 7(2) filings + XBRL",
              "publisher": "NSE", "url": NSE_PIT_PAGE, "status": "unknown", "notes": []}
    filings = list(cache.get("filings") or [])
    trades = list(cache.get("trades") or [])
    have_xml = {t.get("app_id") for t in trades if t.get("app_id")}
    end = today_ist()
    start = end - timedelta(days=days)
    try:
        url = NSE_PIT.format(a=start.strftime("%d-%m-%Y"), b=end.strftime("%d-%m-%Y"))
        r = client.nse_get(url, NSE_PIT_PAGE, timeout=50)
        payload = r.json()
        listed = []
        for row in payload.get("data") or []:
            listed.append({
                "app_id": str(row.get("appId") or ""),
                "symbol": row.get("symbol"),
                "company": row.get("companyName"),
                "broadcast": row.get("broadcastDateTime") or row.get("exchdisstime"),
                "regulation": row.get("regulation"),
                "xml_url": row.get("xmlFileName"),
                "ixbrl_url": row.get("ixbrl"),
                "submission": row.get("typeOfSubmission"),
                "source_url": NSE_PIT_PAGE,
            })
        filings = merge_by_key(filings, listed, "app_id")
        fetched = 0
        xml_fail = 0
        for f in listed:
            if not f.get("xml_url") or f["app_id"] in have_xml:
                continue
            if fetched >= xml_budget:
                status["notes"].append(f"XML budget reached ({xml_budget}); remaining filings listed, amounts not yet parsed.")
                break
            try:
                xr = client.get(f["xml_url"], headers={"Referer": NSE_PIT_PAGE}, timeout=40)
                parsed = parse_pit_xml(xr.content, meta={"app_id": f["app_id"], "xml_url": f["xml_url"],
                                                         "symbol": f.get("symbol"), "company": f.get("company"),
                                                         "broadcast": f.get("broadcast")})
                for p in parsed:
                    p["id"] = "|".join(str(x or "") for x in (p.get("app_id"), p.get("symbol"), p.get("person"),
                                                              p.get("trade_from"), p.get("side"), p.get("quantity"), p.get("context")))
                    p["source_id"] = "nse_pit"
                    p["source_url"] = f.get("xml_url") or NSE_PIT_PAGE
                trades.extend(parsed)
                have_xml.add(f["app_id"])
                fetched += 1
            except Exception as e:  # noqa: BLE001
                xml_fail += 1
                if xml_fail <= 8:
                    status["notes"].append(f"XML {f.get('symbol')} {f.get('app_id')}: {e}")
        # unique trades
        trades = merge_by_key(trades, [], "id") if trades and all(t.get("id") for t in trades) else trades
        seen = set()
        uniq = []
        for t in trades:
            k = t.get("id")
            if k and k in seen:
                continue
            if k:
                seen.add(k)
            uniq.append(t)
        trades = uniq
        dates = [t.get("trade_from") or t.get("filing_date") for t in trades if t.get("trade_from") or t.get("filing_date")]
        status.update({
            "status": "working",
            "as_of": max(dates) if dates else (listed[0]["broadcast"] if listed else None),
            "coverage": f"{min(dates)} to {max(dates)}" if dates else None,
            "filings": len(filings),
            "parsed_trades": len(trades),
            "xml_new": fetched,
            "xml_fail": xml_fail,
        })
        return {"filings": filings, "trades": trades}, status
    except Exception as e:  # noqa: BLE001
        status["status"] = "blocked"
        status["notes"].append(str(e))
        status["filings"] = len(filings)
        status["parsed_trades"] = len(trades)
        return {"filings": filings, "trades": trades}, status


# ---------- Pledge snapshots ----------
def fetch_nse_pledges(client: Client, cache: dict, days: int = 30) -> tuple[dict, dict]:
    """cache = {snapshots: {as_of: [rows]}, latest: str}"""
    status = {"id": "nse_pledges", "name": "NSE promoter pledged-share disclosures (Reg. 31 book)",
              "publisher": "NSE", "url": NSE_PLEDGE_PAGE, "status": "unknown",
              "notes": ["This public API returns a book of current pledge positions, not a labelled creation/release event log. Changes are computed by comparing snapshots."]}
    snapshots = dict(cache.get("snapshots") or {})
    end = today_ist()
    start = end - timedelta(days=days)
    try:
        url = NSE_PLEDGE.format(a=start.strftime("%d-%m-%Y"), b=end.strftime("%d-%m-%Y"))
        r = client.nse_get(url, NSE_PLEDGE_PAGE, timeout=60)
        payload = r.json()
        rows = []
        dates = []
        for row in payload.get("data") or []:
            rec = {
                "company": (row.get("comName") or "").strip(),
                "broadcast": row.get("broadcastDt"),
                "shp_as_of": iso(parse_date(row.get("shp"))),
                "num_shares_pledged": num(row.get("numSharesPledged")),
                "pct_shares_pledged": num(row.get("percSharesPledged")),
                "pct_promoter_holding": num(row.get("percPromoterHolding")),
                "promoter_shares": num(row.get("totPromoterHolding")) or num(row.get("totPromoterShares")),
                "issued_shares": num(row.get("totIssuedShares")),
                "source_id": "nse_pledges",
                "source_url": NSE_PLEDGE_PAGE,
                "label": "REPORTED ANNOUNCEMENT",
            }
            d = iso(parse_date(str(rec["broadcast"]).split()[0] if rec["broadcast"] else None))
            rec["date"] = d
            if d:
                dates.append(d)
            rows.append(rec)
        as_of = max(dates) if dates else today_ist().isoformat()
        snapshots[as_of] = rows
        # keep last 8 snapshot dates
        keep = sorted(snapshots)[-8:]
        snapshots = {k: snapshots[k] for k in keep}
        status.update({"status": "working", "as_of": as_of, "rows": len(rows),
                       "snapshots_kept": list(snapshots)})
        return {"snapshots": snapshots, "latest": as_of}, status
    except Exception as e:  # noqa: BLE001
        status["status"] = "blocked"
        status["notes"].append(str(e))
        status["as_of"] = cache.get("latest")
        return cache, status


# ---------- AMFI monthly (optional live top-up) ----------
def fetch_amfi_month(client: Client, year: int, month: int) -> tuple[list[dict], str | None]:
    import pandas as pd
    from datetime import timedelta as td
    u = AMFI_XLS.format(mon=MON3[month - 1], year=year)
    r = client.get(u, timeout=60, tries=2)
    df = pd.read_excel(io.BytesIO(r.content), header=None, sheet_name=0)
    hdr_row = next((i for i in range(min(10, len(df))) if any("Net Inflow" in str(x) for x in df.iloc[i])), None)
    if hdr_row is None:
        return [], u
    cols = [str(x) for x in df.iloc[hdr_row]]
    ci = next(i for i, c in enumerate(cols) if "Net Inflow" in c)
    per = month_end(year, month).isoformat()
    section = ""
    out = []
    from .util import num as _num
    for i in range(hdr_row + 1, len(df)):
        sr, name = str(df.iloc[i, 0]).strip(), str(df.iloc[i, 1]).strip()
        if name == "nan":
            continue
        v = _num(df.iloc[i, ci])
        if re.match(r"^(I|II|III|IV|V|VI|VII|VIII)$", sr) and v is None:
            section = name
            continue
        if v is None:
            continue
        if name.lower().startswith(("sub total", "total")) or sr.lower().startswith(("sub total", "total")):
            continue
        slug = "amfi_grand_total" if "grand total" in (name + sr).lower() else (
            "amfi_" + _slug(section)[:40] + "__" + _slug(name)[:60]
        )
        out.append({
            "entity_id": slug,
            "section": section or None,
            "name": "Grand total" if slug == "amfi_grand_total" else name,
            "period_end": per,
            "net_inflow_inr_cr": v,
            "source_id": "amfi_monthly",
            "source_url": u,
            "label": "VERIFIED FACT",
        })
    return out, u


def _slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
    return s

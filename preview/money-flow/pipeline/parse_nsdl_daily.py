"""Parse NSDL daily / monthly / archive HTML tables of FPI investment trends."""
from __future__ import annotations

import re
from lxml import html as lhtml
from .util import num, parse_date, iso

EQUITY = "Equity"
CATEGORIES = {
    "Equity": "equity",
    "Debt-General Limit": "debt_general",
    "Debt": "debt_general",
    "Debt-VRR": "debt_vrr",
    "Debt-FAR": "debt_far",
    "Hybrid": "hybrid",
    "Mutual Funds": "mutual_funds",
    "AIFs": "aifs",
}


def parse_fpi_table(html: str | bytes) -> list[dict]:
    """Return one row per reporting date with equity/debt/hybrid/total nets in INR crore.

    Equity net uses the Equity 'Sub-total' row (stock exchange + primary market),
    which is the figure NSDL and the press usually quote. Missing components stay
    None, never zero.
    """
    if isinstance(html, bytes):
        doc = lhtml.document_fromstring(html)
    else:
        doc = lhtml.document_fromstring(html.encode("utf-8") if isinstance(html, str) else html)
    tables = doc.xpath("//table")
    target = None
    for tb in tables:
        text = " ".join(tb.text_content().split())
        if "Gross Purchases" in text and "Net Investment" in text and "Equity" in text:
            target = tb
            break
    if target is None:
        return []

    rows = []
    current_date = None
    current_cat = None
    bucket: dict | None = None
    by_date: dict[str, dict] = {}

    def flush():
        nonlocal bucket
        if bucket and bucket.get("date"):
            d = bucket["date"]
            by_date[d] = {**by_date.get(d, {"date": d}), **bucket}

    for tr in target.xpath(".//tr"):
        cells = [c.text_content().strip() for c in tr.xpath("./th|./td")]
        cells = [re.sub(r"\s+", " ", c) for c in cells]
        if not cells or all(c == "" for c in cells):
            continue
        joined = " ".join(cells)
        if "Daily Trends" in joined or "Reporting Date" in joined or "Stock exchanges compile" in joined:
            continue
        if joined.startswith("Note") or joined.startswith("The above report") or joined.startswith("The data presented"):
            continue
        if cells[0] == "Total" or (len(cells) > 1 and cells[0] == "" and cells[1] == "Total"):
            continue

        # Detect a date in the first cell
        d = parse_date(cells[0]) if cells[0] else None
        if d:
            current_date = iso(d)
            rest = cells[1:]
        else:
            rest = cells

        # rest patterns:
        # [category, route, buy, sell, net, usd, fx]  or
        # [route, buy, sell, net, usd] when category carried
        # [category] only? uncommon
        if not rest:
            continue

        # Identify category vs route
        cat_raw = None
        route = None
        nums = []
        if rest[0] in CATEGORIES or rest[0].startswith("Debt"):
            cat_raw = rest[0]
            current_cat = cat_raw
            if len(rest) > 1 and not _is_numish(rest[1]):
                route = rest[1]
                nums = rest[2:]
            else:
                nums = rest[1:]
        elif rest[0] in {"Stock Exchange", "Primary market & others", "Sub-total",
                         "Equity schemes", "Debt schemes", "Hybrid schemes",
                         "Solution oriented schemes", "Other schemes"}:
            route = rest[0]
            nums = rest[1:]
        else:
            continue

        if current_date is None:
            continue
        rec = by_date.setdefault(current_date, {"date": current_date, "reporting_date": current_date})
        cat = CATEGORIES.get(current_cat or "", None)
        if current_cat and current_cat not in CATEGORIES and current_cat.startswith("Debt"):
            cat = "debt_general"
        buy, sell, net = _three(nums)
        if route == "Sub-total" and cat:
            rec[f"{cat}_buy"] = buy
            rec[f"{cat}_sell"] = sell
            rec[f"{cat}_net"] = net
        elif route == "Stock Exchange" and cat == "equity":
            rec["equity_exchange_net"] = net
            rec.setdefault("equity_buy", None)
            rec.setdefault("equity_sell", None)
            rec.setdefault("equity_net", None)
            # used if a sub-total is missing
            rec["_eq_ex_buy"] = buy
            rec["_eq_ex_sell"] = sell
            rec["_eq_ex_net"] = net
        elif route == "Primary market & others" and cat == "equity":
            rec["_eq_pm_net"] = net

    out = []
    for d, rec in sorted(by_date.items()):
        if rec.get("equity_net") is None:
            ex, pm = rec.get("_eq_ex_net"), rec.get("_eq_pm_net")
            if ex is not None or pm is not None:
                rec["equity_net"] = round((ex or 0) + (pm or 0), 2)
                rec["equity_net_constructed"] = True
        # debt total if components present
        debt_parts = [rec.get(k) for k in ("debt_general_net", "debt_vrr_net", "debt_far_net")]
        if any(v is not None for v in debt_parts) and rec.get("debt_net") is None:
            rec["debt_net"] = round(sum(v or 0 for v in debt_parts), 2)
        # drop scratch
        rec = {k: v for k, v in rec.items() if not k.startswith("_")}
        rec["source_id"] = "nsdl_fpi_daily"
        rec["source_url"] = "https://www.fpi.nsdl.co.in/web/Reports/Latest.aspx"
        rec["label"] = "VERIFIED FACT"
        out.append(rec)
    return out


def _is_numish(s: str) -> bool:
    return num(s) is not None


def _three(nums: list[str]) -> tuple[float | None, float | None, float | None]:
    # Gross purchases, gross sales, net investment (INR cr) — first three numeric cells
    vals = [num(x) for x in nums]
    vals = [v for v in vals]  # keep position
    # skip empties at start
    while vals and vals[0] is None:
        vals = vals[1:]
    buy = vals[0] if len(vals) > 0 else None
    sell = vals[1] if len(vals) > 1 else None
    net = vals[2] if len(vals) > 2 else None
    return buy, sell, net

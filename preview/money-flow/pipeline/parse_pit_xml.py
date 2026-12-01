"""Parse NSE/BSE PIT Regulation 7(2) XBRL (one filing may contain several disclosures)."""
from __future__ import annotations

import re
from lxml import etree
from .util import num, iso, parse_date

# Local-name lookups (namespaces vary)
FIELDS = {
    "Symbol": "symbol",
    "NameOfTheCompany": "company",
    "DateOfFiling": "filing_date",
    "DisclosureUnderRegulation": "regulation",
    "ISINCode": "isin",
    "NameOfThePerson": "person",
    "CategoryOfPerson": "category",
    "TypeOfInstrument": "instrument",
    "SecuritiesAcquiredOrDisposedNumberOfSecurity": "quantity",
    "SecuritiesAcquiredOrDisposedValueOfSecurity": "value_inr",
    "SecuritiesAcquiredOrDisposedTransactionType": "txn_type",
    "SecuritiesHeldPostAcquistionOrDisposalNumberOfSecurity": "post_qty",
    "SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding": "post_pct_raw",
    "SecuritiesHeldPriorToAcquisitionOrDisposalNumberOfSecurity": "prior_qty",
    "SecuritiesHeldPriorToAcquisitionOrDisposalPercentageOfShareholding": "prior_pct_raw",
    "DateOfAllotmentAdviceOrAcquisitionOfSharesOrSaleOfSharesSpecifyFromDate": "trade_from",
    "DateOfAllotmentAdviceOrAcquisitionOfSharesOrSaleOfSharesSpecifyToDate": "trade_to",
    "ModeOfAcquisitionOrDisposal": "mode",
    "DateOfIntimationToCompany": "intimated_on",
    "ExchangeOnWhichTheTradeWasExecuted": "exchange",
}


def local(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_pit_xml(xml: str | bytes, meta: dict | None = None) -> list[dict]:
    if isinstance(xml, str):
        xml = xml.encode("utf-8")
    try:
        root = etree.fromstring(xml)
    except etree.XMLSyntaxError:
        return []
    by_ctx: dict[str, dict] = {}
    company: dict = {}
    for el in root.iter():
        name = local(el.tag)
        if name not in FIELDS:
            continue
        ctx = el.get("contextRef") or "MainI"
        val = (el.text or "").strip()
        key = FIELDS[name]
        if ctx == "MainI" or name in {"Symbol", "NameOfTheCompany", "DateOfFiling", "DisclosureUnderRegulation", "ISINCode"}:
            if val:
                company[key] = val
        if ctx not in by_ctx:
            by_ctx[ctx] = {}
        by_ctx[ctx][key] = val

    out = []
    for ctx, rec in by_ctx.items():
        if not rec.get("txn_type") and rec.get("quantity") is None:
            continue
        row = {**company, **rec, "context": ctx}
        if meta:
            row.update({k: meta[k] for k in meta if k not in row or not row[k]})
        row["quantity"] = num(row.get("quantity"))
        row["value_inr"] = num(row.get("value_inr"))
        row["post_qty"] = num(row.get("post_qty"))
        row["prior_qty"] = num(row.get("prior_qty"))
        row["post_pct"] = _pct(row.get("post_pct_raw"))
        row["prior_pct"] = _pct(row.get("prior_pct_raw"))
        row["value_inr_cr"] = round(row["value_inr"] / 1e7, 4) if row["value_inr"] is not None else None
        row["filing_date"] = iso(parse_date(row.get("filing_date")))
        row["trade_from"] = iso(parse_date(row.get("trade_from")))
        row["trade_to"] = iso(parse_date(row.get("trade_to")))
        row["intimated_on"] = iso(parse_date(row.get("intimated_on")))
        side = (row.get("txn_type") or "").strip().lower()
        if side in {"buy", "purchase", "acquisition", "allotment", "subscription"}:
            row["side"] = "BUY"
        elif side in {"sell", "sale", "disposal", "transfer"}:
            row["side"] = "SELL"
        else:
            row["side"] = (row.get("txn_type") or "").upper() or None
        row["label"] = "REPORTED ANNOUNCEMENT"
        out.append(row)
    return out


def _pct(raw) -> float | None:
    v = num(raw)
    if v is None:
        return None
    # Filings sometimes use a fraction (0.0003 = 0.03%), sometimes already a percent.
    if abs(v) <= 1:
        return round(v * 100, 4)
    return round(v, 4)

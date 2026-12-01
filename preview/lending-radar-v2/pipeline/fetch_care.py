"""CARE (CareEdge): public latest press-release feed + a capped number of rationale PDFs."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

from classify import canonical_rating, classify_action, extract_outlook, extract_ratings, parse_from_to
from http_util import Client, FetchError
from locations import extract_south_gujarat

FEED = "https://www.careratings.com/rrcompany?companyName=IDBI&YearID=2022&fdate=&tdate="
PDF = "https://www.careratings.com/upload/CompanyFiles/PR/"


def _pdf_text(content: bytes, pages: int = 4) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(content)
        fn = f.name
    try:
        p = subprocess.run(["pdftotext", "-l", str(pages), fn, "-"], capture_output=True, text=True, timeout=60)
        return p.stdout or ""
    finally:
        Path(fn).unlink(missing_ok=True)


def _industry(text: str) -> tuple[str | None, str | None]:
    m = re.search(r"Industry classification(.{0,800})", text, re.S | re.I)
    if not m:
        return None, None
    lines = [re.sub(r"\s+", " ", l).strip() for l in m.group(1).splitlines() if l.strip()]
    skip = {"macroeconomic indicator", "sector", "industry", "basic industry", "annexure"}
    labels = [l for l in lines if l.lower() not in skip and not re.match(r"^page\b", l, re.I)]
    if not labels:
        return None, None
    # Prefer the 'Industry' or 'Basic industry' value; keep the joined official labels.
    joined = " / ".join(labels[:4])[:160]
    return joined, "CARE Industry classification table"


def fetch_care(client: Client, max_pdfs: int = 60) -> dict:
    status = {"source": "CARE rrcompany feed + press-release PDFs", "ok": False, "error": None, "rows": 0, "url": FEED}
    rows = []
    try:
        data = client.get_json(FEED, headers={"Referer": "https://www.careratings.com/", "Accept": "application/json"}, timeout=90)
        items = [x for x in (data.get("data") or []) if x.get("FileType") == "PR" and x.get("FileURL")]
        status["feed_items"] = len(items)
        fetched = errs = 0
        for x in items:
            company = (x.get("CompanyName") or "").strip()
            dt = (x.get("PublishedDate") or "")[:10]
            url = PDF + x["FileURL"]
            heading = f"{company}: CARE press release"
            cls = classify_action(heading)
            industry = industry_basis = None
            loc = {"districts": [], "places": [], "snippets": []}
            old_r = new_r = None
            action = "unknown"
            inc = False
            if fetched < max_pdfs:
                try:
                    content = client.get(url, timeout=60, tries=2).content
                    text = _pdf_text(content, pages=5)
                    fetched += 1
                    # first-page table usually has a Rating Action column
                    top = text.split("Details of instruments")[0][:5000]
                    cls = classify_action(top if len(top) > 40 else heading)
                    # refine with table verbs
                    if re.search(r"downgraded from", top, re.I):
                        cls = classify_action("downgraded " + top[:500])
                    elif re.search(r"upgraded from", top, re.I):
                        cls = classify_action("upgraded " + top[:500])
                    old_r, new_r = parse_from_to(top)
                    if not new_r:
                        lts = [r for r in extract_ratings(top) if r["scale"] == "long_term"]
                        if lts:
                            new_r = lts[0]
                    industry, industry_basis = _industry(text)
                    loc = extract_south_gujarat(text)
                    inc = cls["inc"] or bool(re.search(r"ISSUER NOT COOPERATING", text, re.I))
                    action = cls["action"]
                    heading = f"{company}: {action}" + (f" to {new_r['rating']}" if new_r else "")
                except Exception as e:  # noqa: BLE001
                    errs += 1
                    if errs >= 4:
                        status["pdf_note"] = f"stopped PDF fetches after {errs} failures ({e})"
                        max_pdfs = fetched  # stop further PDFs, still record remaining as metadata-only
            if action == "unknown" and fetched >= max_pdfs:
                # metadata only — do not invent an action
                action = "unknown"
                cls = {"action": "unknown", "counted": False, "negative": False, "inc": False, "watch": None, "outlook": None}
            rows.append({
                "id": f"care_{re.sub(r'[^A-Za-z0-9]+','_',x.get('FileURL') or company)[:80]}",
                "agency": "CARE",
                "company": company,
                "date": dt,
                "instrument": None,
                "old_rating": old_r["rating"] if old_r else None,
                "old_rating_scale": old_r["scale"] if old_r else None,
                "old_score": old_r["score"] if old_r else None,
                "new_rating": new_r["rating"] if new_r else None,
                "new_rating_scale": new_r["scale"] if new_r else None,
                "new_score": new_r["score"] if new_r else None,
                "outlook": cls.get("outlook"),
                "action": action,
                "inc": inc,
                "watch": cls.get("watch"),
                "industry": industry,
                "industry_basis": industry_basis,
                "location_districts": loc.get("districts") or [],
                "location_places": loc.get("places") or [],
                "location_snippets": loc.get("snippets") or [],
                "rationale_url": url,
                "source_page": "https://www.careratings.com/",
                "heading": heading[:400],
                "counted": bool(cls.get("counted")) and action != "unknown",
                "negative": bool(cls.get("negative")),
            })
        status["ok"] = True
        status["rows"] = len(rows)
        status["pdfs_parsed"] = fetched
        status["pdf_errors"] = errs
        if fetched < len(items):
            status["note"] = (
                f"Feed listed {len(items)} press releases (about the latest month). "
                f"Action, industry and address were parsed from {fetched} PDFs only, to respect rate limits. "
                f"The rest are stored as company/date/URL with action 'unknown' and are excluded from ratios."
            )
    except FetchError as e:
        status["error"] = str(e)
        status["rows"] = len(rows)
        if rows:
            status["ok"] = True
            status["note"] = "partial"
    return {"status": status, "rows": rows}

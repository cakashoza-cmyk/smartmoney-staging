"""CRISIL: public listing JSON (robots.txt allows it) + monthly rating-actions newsletters."""
from __future__ import annotations

import json
import re
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib.parse import quote

from classify import classify_action, extract_outlook, extract_ratings, parse_from_to
from http_util import Client, FetchError, load_json, save_json
from locations import extract_south_gujarat

LIST = (
    "https://www.crisilratings.com/bin/crisil/listing/rating_sme_listing_service.json?cmd=RR"
    "&resourcePath=/content/crisilratings/en/home/our-business/ratings/rating-rationale"
    "/jcr:content/wrapper_100_par/ratingresultlisting"
)
DOC_BASE = "https://www.crisilratings.com/mnt/winshare/Ratings/RatingList/RatingDocs/"
NEWSLETTER = "https://www.crisilratings.com/en/home/our-business/ratings/newsletters/{year}/{month}/rating-actions.html"
MONTHS = ["january","february","march","april","may","june","july","august","september","october","november","december"]

# Local or committed caches (the first path is used on this box; the project copies travel with the repo).
_ROOT = Path(__file__).resolve().parents[1]
_CANDIDATE_LISTS = [
    _ROOT / "data/cache/crisil_list.json",
    Path("/workspace/ratings/crisil_list.json"),
]
_CANDIDATE_DOCS = [
    _ROOT / "data/cache/crisil_docs.jsonl",
    Path("/workspace/ratings/docs.jsonl"),
]
LEGACY_LIST = next((p for p in _CANDIDATE_LISTS if p.exists()), _CANDIDATE_LISTS[0])
LEGACY_DOCS = next((p for p in _CANDIDATE_DOCS if p.exists()), _CANDIDATE_DOCS[0])


def _dt(s: str) -> str | None:
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _url(filename: str) -> str:
    return DOC_BASE + quote(filename or "")


def from_listing_item(x: dict) -> dict:
    heading = x.get("heading") or ""
    cls = classify_action(heading)
    ratings = extract_ratings(heading)
    old_r, new_r = parse_from_to(heading)
    lt = [r for r in ratings if r["scale"] == "long_term"]
    st = [r for r in ratings if r["scale"] == "short_term"]
    if not new_r and lt:
        new_r = lt[0]
    iname = (x.get("industryName") or "").strip() or None
    date = _dt(x.get("ratingDate") or "")
    return {
        "id": f"crisil_{x.get('prId')}",
        "agency": "CRISIL",
        "company": (x.get("companyName") or "").strip(),
        "date": date,
        "instrument": None,
        "old_rating": old_r["rating"] if old_r else None,
        "old_rating_scale": old_r["scale"] if old_r else None,
        "old_score": old_r["score"] if old_r else None,
        "new_rating": new_r["rating"] if new_r else (lt[0]["rating"] if lt else (st[0]["rating"] if st else None)),
        "new_rating_scale": new_r["scale"] if new_r else (lt[0]["scale"] if lt else (st[0]["scale"] if st else None)),
        "new_score": new_r["score"] if new_r else (lt[0]["score"] if lt else (st[0]["score"] if st else None)),
        "outlook": cls.get("outlook") or extract_outlook(heading),
        "action": cls["action"],
        "inc": cls["inc"],
        "watch": cls["watch"],
        "industry": iname,
        "industry_basis": "CRISIL industryName field" if iname else None,
        "location_districts": [],
        "location_places": [],
        "location_snippets": [],
        "rationale_url": _url(x.get("ratingFileName") or ""),
        "source_page": "https://www.crisilratings.com/en/home/our-business/ratings/rating-rationale.html",
        "heading": heading[:400],
        "counted": cls["counted"],
        "negative": cls["negative"],
        "company_code": x.get("companyCode"),
    }


def load_legacy_list() -> list[dict]:
    if not LEGACY_LIST.exists():
        return []
    return json.loads(LEGACY_LIST.read_text(encoding="utf-8"))


def load_legacy_locations() -> dict[str, dict]:
    """prId -> south Gujarat extract, from previously fetched rationale HTML."""
    out: dict[str, dict] = {}
    if not LEGACY_DOCS.exists():
        return out
    with LEGACY_DOCS.open(encoding="utf-8") as f:
        for line in f:
            o = json.loads(line)
            if o.get("err"):
                continue
            text = " ".join(filter(None, [o.get("about") or "", " ".join(o.get("gjctx") or []), o.get("head") or ""]))
            loc = extract_south_gujarat(text) if o.get("gj") else {"districts": [], "places": [], "snippets": []}
            out[str(o.get("prId"))] = loc
    return out


def fetch_listing(client: Client, cache_dir: Path, min_date: str = "2025-10-01", max_pages: int = 30) -> dict:
    """Incremental listing pull, newest first, stop after min_date. Merge with legacy cache."""
    status = {"source": "CRISIL listing JSON", "ok": False, "error": None, "rows": 0, "url": LIST}
    legacy = load_legacy_list()
    by_id = {str(x.get("prId")): x for x in legacy}
    s = 0
    try:
        while s < max_pages * 1000:
            url = f"{LIST}&start={s}&limit={s + 1000}"
            data = client.get_json(url, timeout=120)
            docs = data.get("docs") or []
            if s == 0:
                status["numFound"] = data.get("numFound")
            if not docs:
                break
            for x in docs:
                by_id[str(x.get("prId"))] = x
            last = _dt(docs[-1].get("ratingDate") or "")
            if last and last < min_date:
                break
            s += 1000
        status["ok"] = True
        status["rows"] = len(by_id)
        status["fetched_pages"] = (s // 1000) + 1
    except FetchError as e:
        status["error"] = str(e)
        status["rows"] = len(by_id)
        if by_id:
            status["ok"] = True
            status["note"] = "partial: using cached listing plus whatever was fetched before the error"
    items = list(by_id.values())
    save_json(cache_dir / "crisil_list_merged.json", {"count": len(items), "docs": None})  # placeholder size guard
    # write a compact id index only; full docs stay in memory for this run
    return {"status": status, "docs": items}


def fetch_newsletters(client: Client, cache_dir: Path, start_year=2025, start_month=11, end_year=2026, end_month=11) -> dict:
    """Monthly upgrade/downgrade/outlook/reaffirm tables with previous and current ratings."""
    status = {"source": "CRISIL monthly rating-actions newsletter", "ok": False, "error": None, "rows": 0, "pages": []}
    rows = []
    y, m = start_year, start_month
    while (y, m) <= (end_year, end_month):
        month = MONTHS[m - 1]
        url = NEWSLETTER.format(year=y, month=month)
        month_num = m
        page_st = {"url": url, "ok": False, "rows": 0}
        try:
            html = client.get_text(url, timeout=60)
            # section headings sit near tables; walk tables in order
            # First table under the page is typically Upgrades, then Downgrades, Outlook, Reaffirmations
            sections = re.split(r"<h[1-4][^>]*>", html, flags=re.I)
            # simpler: all tables, infer action from preceding heading text
            chunks = re.findall(r"(<(?:h[1-4]|h2)[^>]*>.*?)(?=<(?:h[1-4]|h2)|$)", html, flags=re.I | re.S)
            if not chunks:
                chunks = [html]
            # Tables sit in tab panes: Upgrades, Downgrades, Outlook, Reaffirmations.
            ids = re.findall(r'id="(tab-panel-[^"]+)"', html)
            for pid in ids:
                pl = pid.lower()
                if "upgrade" in pl:
                    default_action = "upgrade"
                elif "downgrade" in pl:
                    default_action = "downgrade"
                elif "outlook" in pl:
                    default_action = "outlook_changed"
                elif "reaffirm" in pl:
                    default_action = "reaffirm"
                else:
                    continue
                m = re.search(rf'id="{re.escape(pid)}"', html)
                if not m:
                    continue
                chunk = html[m.start():]
                nxt = re.search(r'id="tab-panel-', chunk[10:])
                part = chunk[: nxt.start() + 10] if nxt else chunk[:100000]
                trs = re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", part)
                for tr in trs:
                    tds = [unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td))).strip() for td in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)]
                    if not tds or tds[0].lower().startswith("company"):
                        continue
                    company = tds[0]
                    prev_lt, prev_st, prev_ol = (tds[1] if len(tds) > 1 else ""), (tds[2] if len(tds) > 2 else ""), (tds[3] if len(tds) > 3 else "")
                    cur_lt, cur_st, cur_ol = (tds[4] if len(tds) > 4 else ""), (tds[5] if len(tds) > 5 else ""), (tds[6] if len(tds) > 6 else "")
                    old = extract_ratings(prev_lt)
                    newr = extract_ratings(cur_lt)
                    old_r = old[0] if old else None
                    new_r = newr[0] if newr else None
                    ol = extract_outlook(cur_ol) or extract_outlook(prev_ol)
                    action = default_action
                    if default_action == "outlook_changed" and ol:
                        action = "outlook_" + ol.lower()
                    date = f"{y:04d}-{month_num:02d}-01"  # month-level; exact day is not on the table
                    rid = f"crisil_nl_{y}_{month_num:02d}_{re.sub(r'[^A-Za-z0-9]+','_',company)[:60]}"
                    counted = True
                    negative = action.startswith("downgrade") or action == "outlook_negative"
                    rows.append({
                        "id": rid,
                        "agency": "CRISIL",
                        "company": company,
                        "date": date,
                        "date_precision": "month",
                        "instrument": None,
                        "old_rating": old_r["rating"] if old_r else None,
                        "old_rating_scale": old_r["scale"] if old_r else None,
                        "old_score": old_r["score"] if old_r else None,
                        "new_rating": new_r["rating"] if new_r else None,
                        "new_rating_scale": new_r["scale"] if new_r else None,
                        "new_score": new_r["score"] if new_r else None,
                        "outlook": ol,
                        "action": action,
                        "inc": False,
                        "watch": None,
                        "industry": None,
                        "industry_basis": None,
                        "location_districts": [],
                        "location_places": [],
                        "location_snippets": [],
                        "rationale_url": url,
                        "source_page": url,
                        "heading": f"{company}: {default_action} {prev_lt} -> {cur_lt} ({cur_ol})",
                        "counted": counted,
                        "negative": negative,
                    })
            page_st["ok"] = True
            page_st["rows"] = sum(1 for r in rows if r["source_page"] == url)
        except FetchError as e:
            page_st["error"] = str(e)
        status["pages"].append(page_st)
        if month_num == 12:
            y, m = y + 1, 1
        else:
            m = month_num + 1
    status["rows"] = len(rows)
    status["ok"] = any(p.get("ok") for p in status["pages"])
    if not status["ok"] and status["pages"]:
        status["error"] = status["pages"][0].get("error")
    save_json(cache_dir / "crisil_newsletters.json", {"status": status, "n": len(rows)})
    return {"status": status, "rows": rows}

"""ICRA: public All Rating Rationales HTML list (and a few paginated POST pages when the token is present)."""
from __future__ import annotations

import re
from datetime import datetime
from html import unescape

from classify import classify_action, extract_outlook, extract_ratings, parse_from_to
from http_util import Client, FetchError

ICRA = "https://www.icra.in"
LIST = ICRA + "/Rating/AllRatingRationales"


def _dt(s: str) -> str | None:
    s = re.sub(r"\s+", " ", s).strip()
    for fmt in ("%d %b %Y", "%d %B %Y", "%B %d, %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_table(html: str) -> list[dict]:
    rows = []
    trs = re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", html)
    for tr in trs:
        tds = [unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td))).strip() for td in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)]
        if not tds or tds[0].lower() in ("date",):
            continue
        if len(tds) < 3:
            continue
        date = _dt(tds[0])
        sector = tds[1] if len(tds) > 1 else ""  # often 'Corporate Debt Rating', not an industry
        title = tds[2] if len(tds) > 2 else ""
        hrefs = re.findall(r'href="([^"]*ShowRationaleReport[^"]*)"', tr, flags=re.I)
        url = hrefs[0] if hrefs else None
        if url and url.startswith("/"):
            url = ICRA + url
        if not date or not title:
            continue
        company = re.split(r"\s*[:;]\s*", title, maxsplit=1)[0].strip()
        cls = classify_action(title)
        ratings = extract_ratings(title)
        old_r, new_r = parse_from_to(title)
        lt = [r for r in ratings if r["scale"] == "long_term"]
        if not new_r and lt:
            new_r = lt[0]
        # ICRA table 'Sector' is the rating franchise (Corporate Debt / Financial / Infra), not an industry.
        industry = None
        basis = None
        rows.append({
            "id": f"icra_{url.split('Id=')[-1]}" if url and "Id=" in url else f"icra_{date}_{re.sub(r'[^A-Za-z0-9]+','_',company)[:50]}",
            "agency": "ICRA",
            "company": company,
            "date": date,
            "instrument": None,
            "old_rating": old_r["rating"] if old_r else None,
            "old_rating_scale": old_r["scale"] if old_r else None,
            "old_score": old_r["score"] if old_r else None,
            "new_rating": new_r["rating"] if new_r else (lt[0]["rating"] if lt else None),
            "new_rating_scale": new_r["scale"] if new_r else (lt[0]["scale"] if lt else None),
            "new_score": new_r["score"] if new_r else (lt[0]["score"] if lt else None),
            "outlook": cls.get("outlook") or extract_outlook(title),
            "action": cls["action"],
            "inc": cls["inc"],
            "watch": cls["watch"],
            "industry": industry,
            "industry_basis": basis,
            "icra_category": sector or None,
            "location_districts": [],
            "location_places": [],
            "location_snippets": [],
            "rationale_url": url or LIST,
            "source_page": LIST,
            "heading": title[:400],
            "counted": cls["counted"],
            "negative": cls["negative"],
        })
    return rows


def fetch_icra(client: Client, max_pages: int = 8) -> dict:
    status = {"source": "ICRA AllRatingRationales HTML", "ok": False, "error": None, "rows": 0, "url": LIST}
    rows = []
    try:
        html = client.get_text(LIST, timeout=60)
        rows.extend(_parse_table(html))
        # Try official pagination POST if the anti-forgery token is on the page.
        token = None
        m = re.search(r'name="__RequestVerificationToken"[^>]*value="([^"]+)"', html)
        if not m:
            m = re.search(r'value="([^"]+)"[^>]*name="__RequestVerificationToken"', html)
        if m:
            token = m.group(1)
        if token:
            for page in range(2, max_pages + 1):
                try:
                    client._wait(ICRA + "/Rating/GetAllRatingRational")
                    r = client.session.post(
                        ICRA + f"/Rating/GetAllRatingRational?page={page}&type=",
                        data={
                            "__RequestVerificationToken": token,
                            "CompanyName": "",
                            "FromDate": "",
                            "ToDate": "",
                            "RatingCategoryName": "",
                        },
                        headers={"Referer": LIST, "X-Requested-With": "XMLHttpRequest"},
                        timeout=45,
                    )
                    if r.status_code >= 400 or not r.text:
                        status.setdefault("pagination_note", f"stopped at page {page}: HTTP {r.status_code}")
                        break
                    extra = _parse_table(r.text)
                    if not extra:
                        break
                    rows.extend(extra)
                except Exception as e:  # noqa: BLE001
                    status.setdefault("pagination_note", f"pagination failed: {e}")
                    break
        # de-dupe by id
        seen = set()
        uniq = []
        for row in rows:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            uniq.append(row)
        rows = uniq
        status["ok"] = True
        status["rows"] = len(rows)
    except FetchError as e:
        status["error"] = str(e)
        status["rows"] = len(rows)
        if rows:
            status["ok"] = True
            status["note"] = "partial"
    return {"status": status, "rows": rows}

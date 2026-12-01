"""India Ratings public RAC listing JSON used by /raclisting/rac/all."""
from __future__ import annotations

from datetime import date

from classify import classify_action, extract_outlook, extract_ratings, parse_from_to
from http_util import Client, FetchError

LIST = "https://www.indiaratings.co.in/pressReleases/GetListing_RAC?type=rac&year={y}&pageNo={p}&searchText="
REFERER = "https://www.indiaratings.co.in/raclisting/rac/all"
PR = "https://www.indiaratings.co.in/pressrelease/{key}"


def fetch_indra(client: Client, min_date: str = "2025-12-01", max_pages: int = 500) -> dict:
    status = {"source": "India Ratings GetListing_RAC JSON", "ok": False, "error": None, "rows": 0, "url": LIST}
    rows = []
    years = list(range(date.today().year, int(min_date[:4]) - 1, -1))
    pages = 0
    try:
        for y in years:
            p = 1
            while pages < max_pages:
                url = LIST.format(y=y, p=p)
                data = client.get_json(url, headers={"Referer": REFERER, "Accept": "application/json"}, timeout=60)
                pages += 1
                if not data:
                    break
                stop = False
                for x in data:
                    dt = (x.get("effectiveDate") or "")[:10]
                    if not dt or dt < min_date:
                        if dt and dt < min_date:
                            stop = True
                        continue
                    title = x.get("pressReleaseTitle") or ""
                    cls = classify_action(title)
                    ratings = extract_ratings(title)
                    old_r, new_r = parse_from_to(title)
                    lt = [r for r in ratings if r["scale"] == "long_term"]
                    if not new_r and lt:
                        new_r = lt[0]
                    iname = (x.get("industryName") or "").strip() or None
                    if iname and iname.lower() in ("others", "other", "n/a", "na"):
                        # agency stated "Others" — keep the label, do not invent a sector
                        pass
                    rows.append({
                        "id": f"indra_{x.get('pressReleaseID')}",
                        "agency": "India Ratings",
                        "company": (x.get("issuerName") or "").strip(),
                        "date": dt,
                        "instrument": None,
                        "old_rating": old_r["rating"] if old_r else None,
                        "old_rating_scale": old_r["scale"] if old_r else None,
                        "old_score": old_r["score"] if old_r else None,
                        "new_rating": new_r["rating"] if new_r else (lt[0]["rating"] if lt else None),
                        "new_rating_scale": new_r["scale"] if new_r else (lt[0]["scale"] if lt else None),
                        "new_score": new_r["score"] if new_r else (lt[0]["score"] if lt else None),
                        "outlook": cls.get("outlook") or extract_outlook(title),
                        "action": cls["action"],
                        "inc": cls["inc"] or bool("non-cooperating" in title.lower() or "non cooperating" in title.lower()),
                        "watch": cls["watch"],
                        "industry": iname,
                        "industry_basis": "India Ratings industryName field" if iname else None,
                        "location_districts": [],
                        "location_places": [],
                        "location_snippets": [],
                        "rationale_url": PR.format(key=x.get("urlKey") or x.get("pressReleaseID")),
                        "source_page": "https://www.indiaratings.co.in/ratings",
                        "heading": title[:400],
                        "counted": cls["counted"],
                        "negative": cls["negative"],
                    })
                oldest = min((x.get("effectiveDate") or "9999")[:10] for x in data)
                if stop or oldest < min_date:
                    break
                p += 1
        status["ok"] = True
        status["rows"] = len(rows)
        status["pages"] = pages
    except FetchError as e:
        status["error"] = str(e)
        status["rows"] = len(rows)
        status["pages"] = pages
        if rows:
            status["ok"] = True
            status["note"] = "partial"
    return {"status": status, "rows": rows}

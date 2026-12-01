"""Acuité live-ratings list, Brickwork homepage press releases, plus probes of Infomerics and NSE."""
from __future__ import annotations

import re
from datetime import datetime
from html import unescape
from urllib.parse import urljoin

from classify import classify_action, extract_outlook, extract_ratings
from http_util import Client, FetchError

ACUITE_LIVE = "https://connect.acuite.in/liveratings?page={p}"
BWR_HOME = "https://www.brickworkratings.com/"
INFO_HOME = "https://www.infomerics.com/"
INFO_PRESS = "https://www.infomerics.com/pressrelease/searchresult"
NSE_PAGE = "https://www.nseindia.com/companies-listing/corporate-sdd-credit-rating-reg30"
NSE_API = "https://www.nseindia.com/api/corporate-credit-rating?index=equities&from_date=01-11-2026&to_date=01-12-2026"


def _dt_acuite(s: str) -> str | None:
    s = s.replace("st", "").replace("nd", "").replace("rd", "").replace("th", "")
    s = re.sub(r"\s+", " ", s).strip()
    for fmt in ("%d %b %y", "%d %B %y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def fetch_acuite(client: Client, max_pages: int = 10) -> dict:
    status = {"source": "Acuité connect.acuite.in/liveratings", "ok": False, "error": None, "rows": 0, "url": ACUITE_LIVE.format(p=1)}
    rows = []
    try:
        for p in range(1, max_pages + 1):
            html = client.get_text(ACUITE_LIVE.format(p=p), timeout=40)
            trs = re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", html)
            n_before = len(rows)
            for tr in trs:
                tds = [unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td))).strip() for td in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)]
                if not tds or tds[0].lower() == "date":
                    continue
                date = _dt_acuite(tds[0])
                company = tds[1] if len(tds) > 1 else ""
                hrefs = re.findall(r'href="([^"]*fcompany-details[^"]*)"', tr, flags=re.I)
                url = hrefs[0] if hrefs else ACUITE_LIVE.format(p=p)
                if not date or not company:
                    continue
                # The list page does not state the rating or the action. Do not invent them.
                rows.append({
                    "id": f"acuite_{date}_{re.sub(r'[^A-Za-z0-9]+','_',company)[:60]}",
                    "agency": "Acuité",
                    "company": company,
                    "date": date,
                    "instrument": None,
                    "old_rating": None,
                    "old_rating_scale": None,
                    "old_score": None,
                    "new_rating": None,
                    "new_rating_scale": None,
                    "new_score": None,
                    "outlook": None,
                    "action": "unknown",
                    "inc": False,
                    "watch": None,
                    "industry": None,
                    "industry_basis": None,
                    "location_districts": [],
                    "location_places": [],
                    "location_snippets": [],
                    "rationale_url": url,
                    "source_page": ACUITE_LIVE.format(p=p),
                    "heading": f"{company}: Acuité live rating listing (action not stated on the list page)",
                    "counted": False,
                    "negative": False,
                })
            if len(rows) == n_before:
                break
        status["ok"] = True
        status["rows"] = len(rows)
        status["note"] = (
            "List page gives company and date only. Action, rating, industry and address are not stated there, "
            "so these rows are excluded from upgrade/downgrade ratios (action = unknown)."
        )
    except FetchError as e:
        status["error"] = str(e)
        status["rows"] = len(rows)
        if rows:
            status["ok"] = True
            status["note"] = "partial"
    return {"status": status, "rows": rows}


def fetch_brickwork(client: Client) -> dict:
    status = {"source": "Brickwork Ratings homepage press-release list", "ok": False, "error": None, "rows": 0, "url": BWR_HOME}
    rows = []
    try:
        html = client.get_text(BWR_HOME, timeout=40)
        # Pattern near: BWR BBB- : Company Name ... href="Admin/PressRelease/....pdf"
        # Work from PDF hrefs and take preceding text.
        for m in re.finditer(r'href="(Admin/PressRelease/[^"]+)"', html, flags=re.I):
            pdf = urljoin(BWR_HOME, unescape(m.group(1)))
            prefix = re.sub(r"<[^>]+>", " ", html[max(0, m.start() - 400): m.start()])
            prefix = unescape(re.sub(r"\s+", " ", prefix)).strip()
            rm = re.search(r"(BWR\s+[A-Z0-9+().-]+)\s*:?\s*([^:]{3,120}?)\s+(Long Term|Short Term|Non Convertible|Bank Loan|Commercial Paper|NCD|$)", prefix, re.I)
            rating = company = None
            if rm:
                rating = rm.group(1)
                company = rm.group(2).strip(" :-")
            else:
                # fallback: last "BWR X : Company"
                rm = re.search(r"(BWR\s+[A-Z0-9+().-]+)\s*:\s*(.+)$", prefix)
                if rm:
                    rating = rm.group(1)
                    company = re.split(r"\s{2,}| Long Term| Short Term| ₹", rm.group(2))[0].strip(" :-")
            if not company:
                # filename
                fn = re.sub(r"%20", " ", m.group(1).split("/")[-1])
                fn = re.sub(r"\s*\(\d+\)", "", fn)
                fn = re.sub(r"\d{1,2}[A-Za-z]+20\d{2}", "", fn)
                company = re.sub(r"[-_]+", " ", fn.replace(".pdf", "")).strip() or "Unknown"
            date = None
            dm = re.search(r"(\d{1,2})(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*(\d{4})", m.group(1), re.I)
            if dm:
                try:
                    date = datetime.strptime(dm.group(1) + dm.group(2)[:3] + dm.group(3), "%d%b%Y").date().isoformat()
                except ValueError:
                    date = None
            ratings = extract_ratings(rating or "")
            new_r = ratings[0] if ratings else None
            heading = f"{company}: {rating or 'Brickwork press release'}"
            cls = classify_action(heading)
            # Homepage usually shows the current rating, not the action verb.
            rows.append({
                "id": f"bwr_{re.sub(r'[^A-Za-z0-9]+','_',m.group(1))[:80]}",
                "agency": "Brickwork",
                "company": company,
                "date": date,
                "instrument": None,
                "old_rating": None,
                "old_rating_scale": None,
                "old_score": None,
                "new_rating": new_r["rating"] if new_r else None,
                "new_rating_scale": new_r["scale"] if new_r else None,
                "new_score": new_r["score"] if new_r else None,
                "outlook": extract_outlook(prefix) or cls.get("outlook"),
                "action": "unknown" if cls["action"] in ("other", "assigned") and "upgrad" not in heading.lower() and "downgrad" not in heading.lower() else cls["action"],
                "inc": cls["inc"],
                "watch": cls["watch"],
                "industry": None,
                "industry_basis": None,
                "location_districts": [],
                "location_places": [],
                "location_snippets": [],
                "rationale_url": pdf,
                "source_page": BWR_HOME,
                "heading": heading[:400],
                "counted": False,  # action usually not stated on the homepage card
                "negative": False,
            })
        # de-dupe by url
        seen = set()
        uniq = []
        for r in rows:
            if r["rationale_url"] in seen:
                continue
            seen.add(r["rationale_url"])
            uniq.append(r)
        rows = uniq
        status["ok"] = True
        status["rows"] = len(rows)
        status["note"] = (
            "Homepage lists recent press releases with a current rating. The action type (upgrade/downgrade) "
            "is usually not stated on the card, so these rows are excluded from ratios. Brickwork remains SEBI-registered."
        )
    except FetchError as e:
        status["error"] = str(e)
        status["rows"] = len(rows)
        if rows:
            status["ok"] = True
    return {"status": status, "rows": rows}


def probe_infomerics(client: Client) -> dict:
    status = {"source": "Infomerics (IVR) website", "ok": False, "error": None, "rows": 0, "url": INFO_PRESS}
    try:
        home = client.get_text(INFO_HOME, timeout=40)
        press = client.get_text(INFO_PRESS, timeout=40)
        # Next.js app; the search-result body is not server-rendered as a rating list.
        has_list = bool(re.search(r"upgrade|downgrade|reaffirm", press, re.I)) and "table" in press.lower()
        status["ok"] = False
        status["error"] = None
        status["note"] = (
            "Homepage and press-release search page load, but the rating list is a client-rendered Next.js app "
            "without a public JSON listing we could collect without a browser session. Marked partial/unavailable. Not bypassed."
        )
        status["home_bytes"] = len(home)
        status["press_bytes"] = len(press)
        status["structured_list"] = has_list
    except FetchError as e:
        status["error"] = str(e)
    return {"status": status, "rows": []}


def probe_nse(client: Client) -> dict:
    status = {"source": "NSE Regulation 30 credit-rating disclosures", "ok": False, "error": None, "rows": 0, "url": NSE_PAGE}
    try:
        r = client.session.get(NSE_PAGE, timeout=20, allow_redirects=True, headers={"User-Agent": client.session.headers["User-Agent"]})
        status["page_status"] = r.status_code
        status["page_bytes"] = len(r.content)
        status["final_url"] = r.url
        if r.status_code >= 400 or len(r.content) < 200:
            status["note"] = (
                f"Public NSE credit-rating page returned HTTP {r.status_code}, {len(r.content)} bytes "
                f"(effective URL {r.url}). Treated as blocked from this environment. Login/captcha was not bypassed."
            )
            return {"status": status, "rows": []}
        api = client.session.get(
            NSE_API,
            timeout=20,
            headers={"Accept": "application/json", "Referer": NSE_PAGE},
        )
        status["api_status"] = api.status_code
        if api.status_code == 200 and api.headers.get("content-type", "").startswith("application/json"):
            data = api.json()
            status["ok"] = True
            status["rows"] = len(data) if isinstance(data, list) else 1
            status["note"] = "NSE API responded; rows are not yet normalised in this version (listed issuers only)."
        else:
            status["note"] = (
                f"NSE API returned HTTP {api.status_code} / {api.headers.get('content-type')}. "
                "Treated as blocked or not usable without a browser session. Not bypassed."
            )
    except Exception as e:  # noqa: BLE001
        status["error"] = str(e)
        status["note"] = f"NSE probe failed ({e}). Marked blocked from this environment. Not bypassed."
    return {"status": status, "rows": []}

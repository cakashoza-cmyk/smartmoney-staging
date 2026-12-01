"""Build the compact JSON bundle the static page loads."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from industry_links import links_for
from signals import all_india, company_signal, group_key_company, industry_metrics, _stance_industry
from backtest import run_backtest

ROOT = Path(__file__).resolve().parents[1]
THRESH = json.loads((ROOT / "config/thresholds.json").read_text(encoding="utf-8"))


def _as_of(actions: list[dict], fallback: date) -> date:
    dates = [a["date"][:10] for a in actions if a.get("date")]
    if not dates:
        return fallback
    return datetime.strptime(max(dates), "%Y-%m-%d").date()


def build(actions: list[dict], source_status: list[dict], as_of: date | None = None) -> dict:
    as_of = as_of or _as_of(actions, date.today())
    # Filter obviously empty
    actions = [a for a in actions if a.get("company") and a.get("date")]

    india = all_india(actions, as_of)

    by_ind = defaultdict(list)
    by_co = defaultdict(list)
    for a in actions:
        ind = (a.get("industry") or "").strip() or None
        if ind:
            by_ind[ind].append(a)
        by_co[group_key_company(a["company"])].append(a)

    industries = []
    for name, acts in by_ind.items():
        m6 = industry_metrics(acts, as_of, 6)
        m12 = industry_metrics(acts, as_of, 12)
        stance, reasons = _stance_industry(m12, m6, india["m12"])
        sg = sorted({d for a in acts for d in (a.get("location_districts") or [])})
        # Attach first source links from reasons if possible — add representative action URLs
        srcs = []
        for a in sorted(acts, key=lambda x: x.get("date") or "", reverse=True)[:8]:
            if a.get("rationale_url") and a.get("action") not in (None, "unknown", "other"):
                srcs.append({"url": a["rationale_url"], "date": a["date"], "agency": a["agency"], "company": a["company"], "action": a["action"]})
        # unique urls
        seen = set()
        src_u = []
        for s in srcs:
            if s["url"] in seen:
                continue
            seen.add(s["url"])
            src_u.append(s)
        # fill reason urls
        for r in reasons:
            if not r.get("url") and src_u:
                r["url"] = src_u[0]["url"]
        industries.append({
            "name": name,
            "stance": stance,
            "reasons": reasons,
            "m6": m6,
            "m12": m12,
            "south_gujarat_districts": sg,
            "links": links_for(name, bool(sg)),
            "sources": src_u[:5],
            "company_count": len({group_key_company(a["company"]) for a in acts}),
        })

    # heat list: hide insufficient with very thin data at the bottom
    order = {"Avoid": 0, "Caution": 1, "OK": 2, "Insufficient data": 3}
    industries.sort(key=lambda x: (order.get(x["stance"], 9), -(x["m12"]["downgrade_share_of_up_down"] or -1), -x["m12"]["actions"]))

    companies = []
    search = [{"t": "industry", "name": i["name"], "stance": i["stance"]} for i in industries]
    as_of_s = as_of.isoformat()
    full_keys = set()
    for key, acts in by_co.items():
        acts_s = sorted(acts, key=lambda a: a.get("date") or "", reverse=True)
        name = acts_s[0]["company"]
        sig = company_signal(acts, as_of)
        inds = sorted({(a.get("industry") or "").strip() for a in acts if (a.get("industry") or "").strip()})
        dists = sorted({d for a in acts for d in (a.get("location_districts") or [])})
        places = sorted({p for a in acts for p in (a.get("location_places") or [])})
        is_sg = bool(dists)
        keep_full = is_sg or sig["stance"] == "Avoid" or any(
            a.get("action") in {"downgrade", "downgrade_inc", "default", "watch_negative", "outlook_negative"}
            for a in acts
        )
        recent = []
        for a in acts_s[:5]:
            recent.append({
                "date": a.get("date"),
                "agency": a.get("agency"),
                "action": a.get("action"),
                "rating": a.get("new_rating"),
                "outlook": a.get("outlook"),
                "inc": bool(a.get("inc")),
                "url": a.get("rationale_url"),
            })
        rec = {
            "key": key,
            "name": name,
            "stance": sig["stance"],
            "trend": sig["trend"],
            "reasons": sig["reasons"],
            "latest": sig["latest"],
            "industries": inds,
            "south_gujarat_districts": dists,
            "south_gujarat_places": places,
            "links": links_for(inds[0] if inds else None, is_sg),
            "recent": recent,
            "action_count": sig["action_count"],
        }
        latest = sig["latest"] or {}
        # Compact row: [name, key, stance, rating, outlook, agency, date, url, trend, sg]
        search.append([
            name, key, sig["stance"],
            latest.get("rating"), latest.get("outlook"), latest.get("agency"),
            latest.get("date"), None, sig["trend"], int(is_sg),
        ])
        if keep_full:
            companies.append(rec)
            full_keys.add(key)
    companies.sort(key=lambda c: (0 if c["south_gujarat_districts"] else 1, c["name"].lower()))

    sg_recent = []
    for a in sorted(actions, key=lambda x: x.get("date") or "", reverse=True):
        if not a.get("location_districts"):
            continue
        if a.get("action") in (None, "unknown"):
            continue
        sg_recent.append({
            "date": a.get("date"),
            "company": a.get("company"),
            "agency": a.get("agency"),
            "action": a.get("action"),
            "rating": a.get("new_rating"),
            "outlook": a.get("outlook"),
            "inc": bool(a.get("inc")),
            "industry": a.get("industry"),
            "districts": a.get("location_districts"),
            "places": a.get("location_places"),
            "url": a.get("rationale_url"),
            "heading": a.get("heading"),
        })
        if len(sg_recent) >= 40:
            break

    dates = [a["date"][:10] for a in actions if a.get("date")]
    usable = [a for a in actions if a.get("action") and a["action"] != "unknown"]
    by_agency = defaultdict(int)
    for a in actions:
        by_agency[a.get("agency") or "Unknown"] += 1

    bt = run_backtest(by_ind, actions, as_of)

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "as_of": as_of.isoformat(),
        "timezone_note": "Dates are as published by the agency (typically India time). Generated time is box-local (Asia/Calcutta).",
        "trust_note": "Built from public credit-rating actions; not a credit decision; educational.",
        "caution_label": "Caution-only. Not back-tested." if not THRESH.get("back_tested") else "Thresholds are documented; see the back-test on this page.",
        "thresholds": THRESH,
        "backtest": bt,
        "source_status": source_status,
        "coverage": {
            "actions": len(actions),
            "usable_actions": len(usable),
            "companies": len(by_co),
            "companies_with_full_card": len(companies),
            "industries_stated": len(industries),
            "south_gujarat_companies": sum(1 for c in companies if c["south_gujarat_districts"]),
            "date_min": min(dates) if dates else None,
            "date_max": max(dates) if dates else None,
            "by_agency": dict(sorted(by_agency.items(), key=lambda kv: -kv[1])),
        },
        "all_india": india,
        "industries": industries,
        "companies": companies,
        "south_gujarat_recent": sg_recent,
        "search": search,
    }

"""Deterministic industry and company signals. Thresholds come from the visible config file."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THRESH = json.loads((ROOT / "config/thresholds.json").read_text(encoding="utf-8"))

UP = {"upgrade"}
DOWN = {"downgrade", "downgrade_inc", "default"}
INC_NEW = {"inc_new", "downgrade_inc"}
D_ACTIONS = {"default"}


def _d(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def window(actions: list[dict], as_of: date, months: int) -> list[dict]:
    start = as_of - timedelta(days=int(months * 30.44))
    out = []
    for a in actions:
        dt = _d(a.get("date"))
        if dt and start <= dt <= as_of:
            out.append(a)
        elif not dt:
            continue
    return out


def _ratio(up: int, down: int) -> float | None:
    if down == 0 and up == 0:
        return None
    if down == 0:
        return None if up == 0 else "inf"
    return round(up / down, 3)


def industry_metrics(actions: list[dict], as_of: date, months: int) -> dict:
    w = window(actions, as_of, months)
    usable = [a for a in w if a.get("action") and a["action"] != "unknown"]
    up = sum(1 for a in usable if a["action"] in UP)
    down = sum(1 for a in usable if a["action"] in DOWN)
    inc = sum(1 for a in usable if a.get("inc") or a["action"] in INC_NEW)
    d_mig = sum(1 for a in usable if a["action"] in D_ACTIONS or a.get("new_rating") == "D")
    notch = [a["new_score"] - a["old_score"] for a in usable if a.get("new_score") is not None and a.get("old_score") is not None and a.get("new_rating_scale") == a.get("old_rating_scale") == "long_term"]
    n = len(usable)
    return {
        "months": months,
        "actions": n,
        "actions_all_including_unknown": len(w),
        "upgrades": up,
        "downgrades": down,
        "upgrade_downgrade_ratio": _ratio(up, down),
        "downgrade_share_of_up_down": None if (up + down) == 0 else round(down / (up + down), 4),
        "inc_moves": inc,
        "inc_share": None if n == 0 else round(inc / n, 4),
        "d_migrations": d_mig,
        "d_share": None if n == 0 else round(d_mig / n, 4),
        "notch_observations": len(notch),
        "net_notch_drift": None if not notch else round(sum(notch) / len(notch), 3),
        "insufficient": n == 0,
    }


def all_india(actions: list[dict], as_of: date) -> dict:
    return {"m6": industry_metrics(actions, as_of, 6), "m12": industry_metrics(actions, as_of, 12)}


def _stance_industry(m12: dict, m6: dict, india12: dict) -> tuple[str, list[dict]]:
    t = THRESH["industry"]
    reasons = []
    if m12["actions"] < t["min_actions_12m"] and (m12["upgrades"] + m12["downgrades"]) < t["min_up_down_12m"]:
        return "Insufficient data", [{
            "text": f"Only {m12['actions']} usable rating actions in 12 months (need {t['min_actions_12m']}, or {t['min_up_down_12m']} upgrades+downgrades).",
            "kind": "coverage",
        }]

    def vs(share, base):
        if share is None or base is None:
            return None
        return round((share - base) * 100, 1)

    dg_gap = vs(m12["downgrade_share_of_up_down"], india12["downgrade_share_of_up_down"])
    inc_gap = vs(m12["inc_share"], india12["inc_share"])
    av, ca = t["avoid"], t["caution"]
    stance = "OK"

    # Avoid
    if (
        m12["upgrades"] + m12["downgrades"] >= av["min_up_down_for_share"]
        and dg_gap is not None
        and dg_gap >= av["downgrade_share_vs_india_pp"]
    ):
        stance = "Avoid"
        reasons.append({
            "text": (
                f"12-month downgrade share is {m12['downgrade_share_of_up_down']*100:.0f}% "
                f"({m12['downgrades']} of {m12['upgrades']+m12['downgrades']} upgrades+downgrades), "
                f"{dg_gap:.0f} pp above the all-India share."
            ),
            "kind": "downgrade_share",
        })
    if m12["d_migrations"] >= av["d_migrations_min"] and (india12["d_share"] or 0) > 0:
        if (m12["d_share"] or 0) >= india12["d_share"] * av["d_rate_vs_india_multiple"]:
            stance = "Avoid"
            reasons.append({
                "text": f"{m12['d_migrations']} migrations to D in 12 months, at least twice the all-India rate.",
                "kind": "default",
            })
    elif m12["d_migrations"] >= av["d_migrations_min"] and m12["d_migrations"] >= 3:
        stance = "Avoid"
        reasons.append({"text": f"{m12['d_migrations']} migrations to D in 12 months.", "kind": "default"})
    if m12["notch_observations"] >= t["min_notch_obs_12m"] and m12["net_notch_drift"] is not None and m12["net_notch_drift"] <= av["net_notch_drift_max"]:
        stance = "Avoid"
        reasons.append({
            "text": f"Net long-term notch drift is {m12['net_notch_drift']:+.2f} over 12 months (negative means weaker ratings).",
            "kind": "notch_drift",
        })

    if stance == "Avoid":
        return stance, reasons[:4]

    # Caution
    if (
        m12["upgrades"] + m12["downgrades"] >= ca["min_up_down_for_share"]
        and dg_gap is not None
        and dg_gap >= ca["downgrade_share_vs_india_pp"]
    ):
        stance = "Caution"
        reasons.append({
            "text": (
                f"12-month downgrade share is {m12['downgrade_share_of_up_down']*100:.0f}%, "
                f"{dg_gap:.0f} pp above all-India."
            ),
            "kind": "downgrade_share",
        })
    if m12["actions"] >= ca["min_actions_for_inc"] and inc_gap is not None and inc_gap >= ca["inc_share_vs_india_pp"]:
        stance = "Caution"
        reasons.append({
            "text": (
                f"Issuer Not Cooperating share is {m12['inc_share']*100:.0f}% of usable actions, "
                f"{inc_gap:.0f} pp above all-India."
            ),
            "kind": "inc",
        })
    if m12["d_migrations"] >= ca["d_migrations_min"]:
        stance = "Caution"
        reasons.append({"text": f"{m12['d_migrations']} migration(s) to D in 12 months.", "kind": "default"})
    if m12["notch_observations"] >= t["min_notch_obs_12m"] and m12["net_notch_drift"] is not None and m12["net_notch_drift"] <= ca["net_notch_drift_max"]:
        stance = "Caution"
        reasons.append({
            "text": f"Net long-term notch drift is {m12['net_notch_drift']:+.2f} over 12 months.",
            "kind": "notch_drift",
        })

    if stance == "Caution":
        return stance, reasons[:4]

    # OK — enough data and not weaker than the market on the main tests
    ratio = m12["upgrade_downgrade_ratio"]
    ratio_s = "n/a" if ratio is None else ("no downgrades" if ratio in (float("inf"), "inf") else f"{ratio:.2f}")
    reasons.append({
        "text": (
            f"12-month upgrade/downgrade ratio is {ratio_s} "
            f"({m12['upgrades']} up, {m12['downgrades']} down), not weaker than the all-India baseline on the Avoid/Caution tests."
        ),
        "kind": "ratio",
    })
    if m6["actions"]:
        reasons.append({
            "text": f"In the last 6 months: {m6['upgrades']} upgrades, {m6['downgrades']} downgrades, {m6['inc_moves']} INC-flagged actions.",
            "kind": "recent",
        })
    return "OK", reasons[:4]


def company_history(actions: list[dict]) -> list[dict]:
    return sorted(actions, key=lambda a: a.get("date") or "", reverse=True)


def _latest_lt(actions: list[dict]) -> dict | None:
    for a in company_history(actions):
        if a.get("new_rating") and a.get("new_rating_scale") == "long_term":
            return a
        if a.get("new_rating") and a.get("new_rating_scale") != "short_term":
            return a
    return None


def company_signal(actions: list[dict], as_of: date) -> dict:
    t = THRESH["company"]
    recent_from = as_of - timedelta(days=int(t["recent_months"] * 30.44))
    hist = company_history(actions)
    recent = [a for a in hist if (_d(a.get("date")) or date.min) >= recent_from]
    latest = _latest_lt(hist)
    inc_out = any(a.get("inc") for a in recent) or (latest or {}).get("inc")
    watch_neg = any(a.get("watch") == "negative" or a.get("action") == "watch_negative" for a in recent)
    outlook_neg = (latest or {}).get("outlook") == "Negative" or any(a.get("action") == "outlook_negative" for a in recent)
    recent_down = any(a.get("action") in DOWN for a in recent)
    inc_and_down = inc_out and recent_down
    latest_rating = (latest or {}).get("new_rating")
    latest_score = (latest or {}).get("new_score")
    reasons = []
    stance = "Insufficient data"

    if not hist:
        return {"stance": "Insufficient data", "reasons": [{"text": "No usable public rating action on file.", "kind": "coverage"}], "latest": None}

    if latest_rating == "D" or (latest and latest.get("action") == "default"):
        stance = "Avoid"
        reasons.append({"text": f"Latest rating is D (default) as of {latest.get('date')}.", "kind": "default", "url": latest.get("rationale_url")})
    elif latest_rating in {"C+", "C", "C-", "CC", "CCC", "CCC+", "CCC-"} and recent_down:
        stance = "Avoid"
        reasons.append({"text": f"Downgraded to {latest_rating} in the last {t['recent_months']} months.", "kind": "downgrade", "url": latest.get("rationale_url")})
    elif inc_and_down:
        stance = "Avoid"
        reasons.append({"text": "Issuer Not Cooperating together with a downgrade in the recent window.", "kind": "inc", "url": (recent[0].get("rationale_url") if recent else None)})

    if stance != "Avoid":
        if inc_out:
            stance = "Caution"
            reasons.append({"text": "Issuer Not Cooperating is flagged on a recent action.", "kind": "inc", "url": next((a.get("rationale_url") for a in recent if a.get("inc")), None)})
        if watch_neg:
            stance = "Caution"
            reasons.append({"text": "Rating watch is Negative.", "kind": "watch", "url": next((a.get("rationale_url") for a in recent if a.get("watch") == "negative" or a.get("action") == "watch_negative"), None)})
        if outlook_neg:
            stance = "Caution"
            reasons.append({"text": "Outlook is Negative.", "kind": "outlook", "url": (latest or {}).get("rationale_url")})
        if recent_down:
            stance = "Caution"
            reasons.append({"text": f"At least one downgrade in the last {t['recent_months']} months.", "kind": "downgrade", "url": next((a.get("rationale_url") for a in recent if a.get("action") in DOWN), None)})
        if latest_rating in {"BB+", "BB", "BB-", "B+", "B", "B-", "CCC+", "CCC", "CCC-", "CC", "C+", "C", "C-"}:
            if stance != "Caution":
                stance = "Caution"
            reasons.append({"text": f"Latest long-term rating is {latest_rating}, which is below investment grade (BBB-).", "kind": "level", "url": (latest or {}).get("rationale_url")})

    if stance == "Insufficient data" or (stance != "Avoid" and stance != "Caution"):
        # OK only if we have a BBB- or better rating and none of the caution flags
        if latest_score is not None and latest_rating and latest_score >= 13 and not inc_out and not watch_neg and not recent_down and not outlook_neg:
            # BBB- score: LT_ORDER has BBB- at index... AAA=22? LT_ORDER length 24, BBB- is index 9, score = 24-9=15? Let me not hardcode 13.
            # We'll set OK if latest is BBB- or above using the rating string set.
            pass
        ok_ratings = {"AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-"}
        if latest_rating in ok_ratings and not inc_out and not watch_neg and not recent_down and not outlook_neg:
            stance = "OK"
            reasons = [{
                "text": f"Latest long-term rating is {latest_rating}" + (f" / {latest.get('outlook')}" if latest.get("outlook") else "") + f" ({latest.get('agency')} on {latest.get('date')}). No recent downgrade, INC or negative watch.",
                "kind": "level",
                "url": latest.get("rationale_url"),
            }]
        elif stance not in ("Avoid", "Caution"):
            stance = "Insufficient data"
            reasons = [{
                "text": "Public actions are on file, but there is not enough of a stated rating or recent trend to take a view.",
                "kind": "coverage",
                "url": (hist[0].get("rationale_url") if hist else None),
            }]

    # trend word
    trend = "Unknown"
    if recent_down and any(a.get("action") in UP for a in recent):
        trend = "Mixed"
    elif recent_down:
        trend = "Weaker"
    elif any(a.get("action") in UP for a in recent):
        trend = "Stronger"
    elif any(a.get("action") == "reaffirm" for a in recent):
        trend = "Reaffirmed"
    elif inc_out:
        trend = "INC"

    return {
        "stance": stance,
        "reasons": reasons[:4],
        "trend": trend,
        "latest": {
            "rating": latest_rating,
            "outlook": (latest or {}).get("outlook"),
            "agency": (latest or {}).get("agency"),
            "date": (latest or {}).get("date"),
            "url": (latest or {}).get("rationale_url"),
            "inc": bool((latest or {}).get("inc") or inc_out),
            "watch": (latest or {}).get("watch"),
        } if latest else None,
        "action_count": len(hist),
        "recent_count": len(recent),
    }


def group_key_company(name: str) -> str:
    return re_norm(name)


def re_norm(name: str) -> str:
    s = (name or "").lower()
    s = s.replace("&", " and ")
    s = re_sub_legal(s)
    s = " ".join(s.split())
    return s


def re_sub_legal(s: str) -> str:
    import re
    s = re.sub(r"[.,'`’]", " ", s)
    s = re.sub(r"\b(private|pvt|pvt ltd|ltd|limited|llp|llc|inc|corp|corporation|company)\b", " ", s)
    return s


# late import avoided - fix cleanly
import re  # noqa: E402

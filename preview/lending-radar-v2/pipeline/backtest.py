"""Simple, honest back-test: does a high 6-month downgrade share predict later D migrations?

This is not a model validation for lending. It is a descriptive check on the public rating history we have.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

from signals import industry_metrics, window


def _d(s: str | None):
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def run_backtest(actions_by_industry: dict[str, list[dict]], all_actions: list[dict], as_of: date) -> dict:
    """Split history in half: form a 6-month signal window, then a 6-month outcome window."""
    # Need ~12 months of history ending at as_of.
    outcome_end = as_of
    outcome_start = as_of - timedelta(days=184)
    signal_end = outcome_start - timedelta(days=1)
    signal_start = signal_end - timedelta(days=184)

    def in_range(a, a0, a1):
        dt = _d(a.get("date"))
        return dt and a0 <= dt <= a1

    rows = []
    for ind, acts in actions_by_industry.items():
        if ind in (None, "", "Unknown"):
            continue
        sig = [a for a in acts if in_range(a, signal_start, signal_end) and a.get("action") not in (None, "unknown")]
        out = [a for a in acts if in_range(a, outcome_start, outcome_end) and a.get("action") not in (None, "unknown")]
        up = sum(1 for a in sig if a["action"] == "upgrade")
        down = sum(1 for a in sig if a["action"] in {"downgrade", "downgrade_inc", "default"})
        if up + down < 6:
            continue
        dg_share = down / (up + down)
        d_later = sum(1 for a in out if a["action"] == "default" or a.get("new_rating") == "D")
        d_rate = d_later / len(out) if out else None
        rows.append({
            "industry": ind,
            "signal_up": up,
            "signal_down": down,
            "downgrade_share": round(dg_share, 4),
            "outcome_actions": len(out),
            "d_migrations_later": d_later,
            "d_rate_later": None if d_rate is None else round(d_rate, 4),
        })

    if len(rows) < 8:
        return {
            "enough_history": False,
            "summary": "not enough history",
            "detail": (
                f"Need at least 8 industries with 6 or more upgrades+downgrades in the signal window "
                f"({signal_start.isoformat()} to {signal_end.isoformat()}). Found {len(rows)}."
            ),
            "signal_window": [signal_start.isoformat(), signal_end.isoformat()],
            "outcome_window": [outcome_start.isoformat(), outcome_end.isoformat()],
            "industries_tested": len(rows),
        }

    rows.sort(key=lambda r: r["downgrade_share"], reverse=True)
    mid = max(1, len(rows) // 3)
    high = rows[:mid]
    low = rows[-mid:]

    def avg_d(group):
        rates = [r["d_rate_later"] for r in group if r["d_rate_later"] is not None]
        counts = [r["d_migrations_later"] for r in group]
        return {
            "n": len(group),
            "mean_downgrade_share": round(sum(r["downgrade_share"] for r in group) / len(group), 4),
            "total_d_later": sum(counts),
            "mean_d_rate_later": None if not rates else round(sum(rates) / len(rates), 4),
        }

    h, l = avg_d(high), avg_d(low)
    edge = None
    if h["mean_d_rate_later"] is not None and l["mean_d_rate_later"] is not None:
        edge = round(h["mean_d_rate_later"] - l["mean_d_rate_later"], 4)
    if edge is None:
        verdict = "not enough history"
        text = "Outcome default rates could not be compared (missing outcome actions)."
    elif edge > 0.005:
        verdict = "weak positive association"
        text = (
            f"Industries in the highest third of 6-month downgrade share had a later 6-month D-migration rate "
            f"of {h['mean_d_rate_later']*100:.2f}%, versus {l['mean_d_rate_later']*100:.2f}% in the lowest third "
            f"(difference {edge*100:.2f} pp). This is a descriptive split only, with a short history; it is not a validated lending rule."
        )
    elif edge < -0.005:
        verdict = "no edge (reversed)"
        text = (
            f"The high-downgrade-share third had a *lower* later D-migration rate "
            f"({h['mean_d_rate_later']*100:.2f}% vs {l['mean_d_rate_later']*100:.2f}%). No usable edge on this sample."
        )
    else:
        verdict = "no edge"
        text = (
            f"Later D-migration rates were similar in the high and low downgrade-share thirds "
            f"({h['mean_d_rate_later']*100:.2f}% vs {l['mean_d_rate_later']*100:.2f}%). No usable edge on this sample."
        )

    return {
        "enough_history": True,
        "summary": verdict,
        "detail": text,
        "signal_window": [signal_start.isoformat(), signal_end.isoformat()],
        "outcome_window": [outcome_start.isoformat(), outcome_end.isoformat()],
        "industries_tested": len(rows),
        "high_downgrade_third": h,
        "low_downgrade_third": l,
        "edge_d_rate": edge,
        "method": (
            "For each agency-stated industry with at least 6 upgrades+downgrades in a 6-month signal window, "
            "compare the later 6-month share of D migrations in the highest versus lowest third of downgrade share. "
            "Newsletter rows dated to the first of the month are included at that month date."
        ),
        "top_high": high[:8],
        "top_low": list(reversed(low[-8:])),
    }

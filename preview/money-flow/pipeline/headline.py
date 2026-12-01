"""Deterministic 3–4 line summary of where money went. No recommendations, no invented numbers."""
from __future__ import annotations

from datetime import timedelta

from .util import cr_phrase, inr_cr, parse_date


def build_headline(parts: dict) -> dict:
    lines = []
    as_of = parts.get("as_of")

    fpi_w = (parts.get("fpi_windows") or {}).get("1w") or {}
    if fpi_w.get("status") == "ok" and fpi_w.get("value") is not None:
        phrase = cr_phrase(fpi_w["value"], "FPIs")
        end = fpi_w.get("last") or fpi_w.get("end")
        lines.append(
            f"{phrase} of Indian equity in the week to {end} "
            f"(NSDL daily confirmed flows, {fpi_w['observations']} reporting days)."
        )
    else:
        lines.append("FPI equity flows for the latest week are insufficient data (NSDL daily confirmed series).")

    nse_w = (parts.get("nse_windows") or {}).get("1w") or {}
    if nse_w.get("status") == "ok" and nse_w.get("fii_net") is not None and nse_w.get("dii_net") is not None:
        fii = cr_phrase(nse_w["fii_net"], "Foreign investors (NSE provisional, cash market)")
        dii = cr_phrase(nse_w["dii_net"], "domestic institutions")
        end = nse_w.get("last") or nse_w.get("end")
        lines.append(f"{fii}; {dii}, in the week to {end} ({nse_w['observations']} sessions).")
    elif (parts.get("nse_windows") or {}).get("available_days"):
        n = parts["nse_windows"]["available_days"]
        last = parts["nse_windows"].get("last")
        lines.append(
            f"NSE provisional FII/DII history covers only {n} session(s)"
            + (f", last {last}" if last else "")
            + " — not enough for a week, month, quarter or year total (Insufficient data, not zero)."
        )

    amfi = parts.get("amfi_latest") or {}
    if amfi.get("period") and amfi.get("equity_open_ended") is not None:
        v = amfi["equity_open_ended"]
        verb = "net inflow of" if v > 0 else "net outflow of" if v < 0 else "a flat"
        extra = []
        for key, label in (("small_cap", "small-cap schemes"), ("mid_cap", "mid-cap schemes"),
                           ("large_cap", "large-cap schemes")):
            if amfi.get(key) is not None:
                extra.append(f"{label} {inr_cr(amfi[key])}")
        tail = "; ".join(extra)
        lines.append(
            f"Mutual funds had a {verb} {inr_cr(abs(v)) if v != 0 else '₹0 cr'} in open-ended equity schemes "
            f"in { _month_label(amfi['period']) } (AMFI)"
            + (f" — {tail}." if tail else ".")
        )
    else:
        lines.append("AMFI monthly mutual-fund category inflows for the latest month are insufficient data.")

    sec = parts.get("sector_latest") or {}
    if sec.get("period_end") and sec.get("top_in") and sec.get("top_out"):
        inn, out = sec["top_in"], sec["top_out"]
        if inn.get("value") is not None and out.get("value") is not None:
            lines.append(
                f"In the NSDL fortnight to {sec['period_end']}, FPIs' largest equity inflow was "
                f"{inn['industry']} ({inr_cr(inn['value'])}) and the largest outflow was "
                f"{out['industry']} ({inr_cr(out['value'])})."
            )

    # Keep 3–4 lines; drop the NSE-insufficient line if we already have 4 stronger ones
    if len(lines) > 4:
        lines = [ln for ln in lines if "covers only" not in ln][:4]
        if len(lines) > 4:
            lines = lines[:4]

    return {
        "as_of": as_of,
        "lines": lines,
        "method": (
            "Each line is a fixed template filled with sums already computed from official series. "
            "A window is shown only when it has enough observations; otherwise it is called insufficient data, never zero. "
            "No language model writes these figures. This is a description of where disclosed money went, not a view on what to buy or sell."
        ),
    }


def _month_label(period_end: str) -> str:
    d = parse_date(period_end)
    if not d:
        return period_end
    return d.strftime("%B %Y")

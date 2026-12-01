"""Shared helpers: IST dates, number parsing, JSON I/O. Never invents a zero for missing data."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))
MON = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
MON_LONG = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August",
     "September", "October", "November", "December"], 1)}


def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()


def iso_now() -> str:
    return now_ist().strftime("%Y-%m-%d %H:%M IST")


def parse_date(s: str | None) -> date | None:
    if not s:
        return None
    t = str(s).strip()
    t = t.replace(",", " ").replace("/", "-")
    t = re.sub(r"\s+", " ", t)
    # drop time
    t = re.split(r"[ T]", t, maxsplit=1)[0] if re.search(r"\d{4}", t) else t
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y", "%d-%B-%Y", "%d-%b-%y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    m = re.match(r"(\d{1,2})[- ]([A-Za-z]{3,9})[- ](\d{4})", t)
    if m:
        mon = MON.get(m.group(2)[:3].title()) or MON_LONG.get(m.group(2).lower())
        if mon:
            return date(int(m.group(3)), mon, int(m.group(1)))
    return None


def iso(d: date | datetime | str | None) -> str | None:
    if d is None:
        return None
    if isinstance(d, datetime):
        return d.date().isoformat()
    if isinstance(d, date):
        return d.isoformat()
    p = parse_date(d)
    return p.isoformat() if p else None


def num(x) -> float | None:
    if x is None:
        return None
    if isinstance(x, (int, float)) and x == x and x != float("inf") and x != float("-inf"):
        return float(x)
    s = str(x).strip()
    if not s or s.lower() in {"nan", "na", "n/a", "none", "-", "—", "null"}:
        return None
    s = s.replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "")
    s = s.replace(" ", "")
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if s.startswith("−") or s.startswith("–"):
        neg, s = True, s[1:]
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def month_end(y: int, m: int) -> date:
    if m == 12:
        return date(y, 12, 31)
    return date(y, m + 1, 1) - timedelta(days=1)


def months_back(end: date, n: int) -> list[date]:
    """Last n month-end dates up to and including the month of end."""
    y, m = end.year, end.month
    out = []
    for _ in range(n):
        out.append(month_end(y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def daterange_inclusive(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def dump_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def merge_by_key(old: list[dict], new: list[dict], key: str) -> list[dict]:
    m = {r[key]: r for r in old if r.get(key)}
    for r in new:
        if r.get(key):
            m[r[key]] = r
    return [m[k] for k in sorted(m)]


def window_sum(series: list[dict], field: str, start: date, end: date, min_obs: int) -> dict:
    """Sum field over [start, end]. Missing observations are skipped; if too few, status is insufficient."""
    vals = []
    for r in series:
        d = parse_date(r.get("date") or r.get("period_end"))
        if d is None or d < start or d > end:
            continue
        v = r.get(field)
        if v is None:
            continue
        vals.append((d, float(v)))
    if len(vals) < min_obs:
        return {
            "value": None,
            "status": "insufficient_data",
            "observations": len(vals),
            "min_required": min_obs,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
    return {
        "value": round(sum(v for _, v in vals), 2),
        "status": "ok",
        "observations": len(vals),
        "first": vals[0][0].isoformat(),
        "last": vals[-1][0].isoformat(),
        "start": start.isoformat(),
        "end": end.isoformat(),
    }


def cr_phrase(v: float | None, kind: str) -> str | None:
    """Factual wording for a net flow. Returns None if value is missing (never '₹0' for unknown)."""
    if v is None:
        return None
    absv = f"₹{abs(v):,.0f} cr".replace(".0", "") if abs(v) >= 10 else f"₹{abs(v):,.2f} cr"
    # Indian grouping via format later in UI; here keep simple
    absv = inr_cr(v)
    if v > 0:
        return f"{kind} bought a net {absv}"
    if v < 0:
        return f"{kind} sold a net {absv}"
    return f"{kind} were flat (net ₹0 cr)"


def inr_cr(v: float) -> str:
    sign = "−" if v < 0 else ""
    x = abs(v)
    # Indian-style grouping
    s = f"{x:,.2f}" if x < 10 else f"{int(round(x)):,}"
    # use en-IN-ish commas
    if "." not in s:
        s = _indian_commas(int(round(x)))
    else:
        whole, frac = f"{x:.2f}".split(".")
        s = _indian_commas(int(whole)) + "." + frac
    return f"{sign}₹{s} cr"


def _indian_commas(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.append(head[-2:])
        head = head[:-2]
    if head:
        parts.append(head)
    return ",".join(reversed(parts + [tail])) if False else (
        (head + "," if head else "") + ",".join(reversed(parts) if parts else []) + (("," if parts else "") + tail)
    )


# Fix _indian_commas more clearly
def _indian_commas(n: int) -> str:  # noqa: F811
    s = str(abs(int(n)))
    if len(s) <= 3:
        return s
    last3, rest = s[-3:], s[:-3]
    groups = []
    while rest:
        groups.append(rest[-2:])
        rest = rest[:-2]
    return ",".join(reversed(groups)) + "," + last3

#!/usr/bin/env python3
"""Fetch public rating actions, build signals, write the static data bundle."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_bundle import build
from fetch_care import fetch_care
from fetch_crisil import fetch_listing, fetch_newsletters, from_listing_item, load_legacy_locations
from fetch_icra import fetch_icra
from fetch_indra import fetch_indra
from fetch_other import fetch_acuite, fetch_brickwork, probe_infomerics, probe_nse
from http_util import Client, save_json
from locations import extract_south_gujarat

DATA = ROOT / "data"
CACHE = DATA / "cache"
PROC = DATA / "processed"
WEBDATA = ROOT / "web" / "data"


def attach_crisil_locations(rows: list[dict], loc_by_prid: dict) -> None:
    for r in rows:
        if r.get("agency") != "CRISIL":
            continue
        prid = (r.get("id") or "").replace("crisil_", "")
        loc = loc_by_prid.get(prid)
        if not loc:
            continue
        r["location_districts"] = loc.get("districts") or []
        r["location_places"] = loc.get("places") or []
        r["location_snippets"] = loc.get("snippets") or []


def dedupe(rows: list[dict]) -> list[dict]:
    """Prefer daily listing rows over month-dated newsletter rows for the same company/action/month."""
    # First pass: exact id
    by_id = {}
    for r in rows:
        by_id[r["id"]] = r
    rows = list(by_id.values())

    def month(r):
        return (r.get("date") or "")[:7]

    listing = [r for r in rows if r.get("agency") == "CRISIL" and r.get("date_precision") != "month"]
    news = [r for r in rows if r.get("agency") == "CRISIL" and r.get("date_precision") == "month"]
    others = [r for r in rows if not (r.get("agency") == "CRISIL")]

    def key(r):
        return (r.get("company", "").lower(), r.get("action"), month(r), r.get("new_rating"))

    listing_keys = {key(r) for r in listing}
    kept_news = []
    for r in news:
        if key(r) in listing_keys:
            continue
        # also drop if same company+month+new_rating exists on a listing row (action may differ slightly)
        alt = (r.get("company", "").lower(), month(r), r.get("new_rating"))
        if any((x.get("company", "").lower(), month(x), x.get("new_rating")) == alt and x.get("new_rating") for x in listing):
            continue
        kept_news.append(r)
    return listing + kept_news + others


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-fetch", action="store_true", help="Rebuild from data/processed/actions.jsonl only")
    ap.add_argument("--min-date", default="2025-10-01")
    ap.add_argument("--care-pdfs", type=int, default=40)
    ap.add_argument("--indra-pages", type=int, default=400)
    ap.add_argument("--crisil-pages", type=int, default=8, help="Max listing pages of 1000 (newest first)")
    ap.add_argument("--pause", type=float, default=1.0)
    args = ap.parse_args()

    CACHE.mkdir(parents=True, exist_ok=True)
    PROC.mkdir(parents=True, exist_ok=True)
    WEBDATA.mkdir(parents=True, exist_ok=True)

    if args.skip_fetch and (PROC / "actions.jsonl").exists():
        actions = [json.loads(l) for l in (PROC / "actions.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        source_status = json.loads((PROC / "source_status.json").read_text(encoding="utf-8"))
    else:
        client = Client(pause=args.pause)
        source_status = []
        actions: list[dict] = []
        existing_path = PROC / "actions.jsonl"
        if existing_path.exists():
            for line in existing_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    actions.append(json.loads(line))
            print(f"loaded {len(actions)} existing actions", flush=True)

        print("CRISIL listing…", flush=True)
        listing = fetch_listing(client, CACHE, min_date=args.min_date, max_pages=args.crisil_pages)
        source_status.append(listing["status"])
        print("  docs", listing["status"], flush=True)
        loc_by_prid = load_legacy_locations()
        print("  location cache", len(loc_by_prid), flush=True)
        crisil_rows = [from_listing_item(x) for x in listing["docs"]]
        crisil_rows = [r for r in crisil_rows if r.get("date") and r["date"] >= args.min_date]
        attach_crisil_locations(crisil_rows, loc_by_prid)
        actions.extend(crisil_rows)

        print("CRISIL newsletters…", flush=True)
        news = fetch_newsletters(client, CACHE, start_year=2025, start_month=11, end_year=2026, end_month=11)
        source_status.append(news["status"])
        print("  newsletter", news["status"].get("rows"), "ok", news["status"].get("ok"), flush=True)
        actions.extend(news["rows"])

        print("India Ratings…", flush=True)
        indra = fetch_indra(client, min_date=max(args.min_date, "2025-12-01"), max_pages=args.indra_pages)
        source_status.append(indra["status"])
        print("  indra", indra["status"], flush=True)
        actions.extend(indra["rows"])

        print("ICRA…", flush=True)
        icra = fetch_icra(client, max_pages=8)
        source_status.append(icra["status"])
        print("  icra", icra["status"], flush=True)
        actions.extend(icra["rows"])

        print("CARE…", flush=True)
        care = fetch_care(client, max_pdfs=args.care_pdfs)
        source_status.append(care["status"])
        print("  care", care["status"], flush=True)
        actions.extend(care["rows"])

        print("Acuité…", flush=True)
        acuite = fetch_acuite(client, max_pages=10)
        source_status.append(acuite["status"])
        print("  acuite", acuite["status"], flush=True)
        actions.extend(acuite["rows"])

        print("Brickwork…", flush=True)
        bwr = fetch_brickwork(client)
        source_status.append(bwr["status"])
        print("  bwr", bwr["status"], flush=True)
        actions.extend(bwr["rows"])

        print("Infomerics probe…", flush=True)
        info = probe_infomerics(client)
        source_status.append(info["status"])

        print("NSE probe…", flush=True)
        nse = probe_nse(client)
        source_status.append(nse["status"])

        actions = dedupe(actions)
        with (PROC / "actions.jsonl").open("w", encoding="utf-8") as f:
            for a in actions:
                f.write(json.dumps(a, ensure_ascii=False) + "\n")
        save_json(PROC / "source_status.json", source_status)

    print(f"Building bundle from {len(actions)} actions…", flush=True)
    bundle = build(actions, source_status)
    save_json(PROC / "bundle.json", bundle)
    save_json(WEBDATA / "bundle.json", bundle)
    # compact JSON for the static page (indent wastes megabytes)
    (WEBDATA / "bundle.json").write_text(json.dumps(bundle, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # also copy thresholds next to the page
    save_json(WEBDATA / "thresholds.json", bundle["thresholds"])
    cov = bundle["coverage"]
    print("coverage", json.dumps(cov, indent=2))
    print("backtest", bundle["backtest"].get("summary"), bundle["backtest"].get("detail", "")[:200])
    print("sources:")
    for s in source_status:
        print(" -", s.get("source"), "ok=" + str(s.get("ok")), "rows=" + str(s.get("rows")), (s.get("error") or s.get("note") or "")[:120])


if __name__ == "__main__":
    main()

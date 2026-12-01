from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config/industry_links.json").read_text(encoding="utf-8"))


def links_for(industry: str | None, south_gujarat: bool) -> list[dict]:
    """Return Know the Industry links only when helpful and not misleading."""
    if not industry:
        return []
    ind = industry.lower()
    base = CFG["know_industry_base"]
    out = []
    # specific live slugs require a clear sub-segment match AND a South Gujarat flag
    # (these pages are about the Surat cluster).
    if south_gujarat:
        for slug, meta in CFG["live_slugs"].items():
            if any(k.lower() in ind for k in meta["match"]):
                out.append({"title": meta["title"], "slug": slug, "url": f"{base}?i={slug}"})
        if not out and any(k in ind for k in CFG["chain_index_when"]):
            out.append({"title": "Surat textile value chain", "slug": None, "url": base})
    elif any(k in ind for k in CFG["chain_index_when"]):
        # nationwide textile industry: point to the cluster pages as local context, labelled as such
        out.append({
            "title": "Surat textile pages (local cluster context, not all-India)",
            "slug": None,
            "url": base,
        })
    return out

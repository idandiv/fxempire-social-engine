"""Step 2 — Rule filter (code, no AI).

Cuts the raw calendar (hundreds of releases) down to a short list of candidate *events* and records,
for every release removed, which rule removed it. Companion releases (CPI MoM + YoY + core, the Fed
decision + statement + projections + press conference) are merged into one event.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from common import RunContext, fmt_et, fmt_gmt, fmt_day, load_yaml, parse_utc

COUNTRY_LABEL = {
    "united-states": "US", "euro-area": "Euro Area", "germany": "Germany", "france": "France",
    "italy": "Italy", "united-kingdom": "UK", "japan": "Japan", "china": "China", "canada": "Canada",
    "australia": "Australia", "new-zealand": "New Zealand", "switzerland": "Switzerland",
}


def _num(s: str):
    m = re.search(r"-?\d+(?:\.\d+)?", (s or "").replace(",", "").replace("−", "-"))
    return float(m.group(0)) if m else None


def direction(forecast: str, previous: str) -> str:
    """Plain-words reading of forecast vs previous, computed in code so the model never has to infer it.
    Added after run 1, where the ranking model called China PPI at +5.2% 'deflation'."""
    f, p = _num(forecast), _num(previous)
    if f is None or p is None:
        return ""
    move = "same as previous" if f == p else ("higher than previous" if f > p else "lower than previous")
    sign = "both positive" if f > 0 and p > 0 else ("both negative" if f < 0 and p < 0 else
                                                    ("forecast negative" if f < 0 else ("forecast positive" if f > 0 else "forecast zero")))
    return f"forecast {move}; {sign}"


def _theme(category: str, name: str, themes: dict) -> str:
    cat = (category or "").lower()
    if any(cat.startswith(k) for k in themes["policy"]):   # decisions, statements, pressers, speeches
        return "policy"
    hay = f"{cat} {name}".lower()
    for theme, keys in themes.items():
        if any(k in hay for k in keys):
            return theme
    return "other"


def run(ctx: RunContext, events: list[dict]) -> dict:
    cfg = load_yaml("rules.yaml")
    tracked = cfg["tracked_economies"]
    r4_patterns = [p.lower() for p in cfg["rules"]["R4_auction_or_routine"]["name_patterns"]]
    r5_keep = [p.lower() for p in cfg["rules"]["R5_minor_speaker"]["keep_titles"]]

    skipped: list[dict] = []
    kept: list[dict] = []

    def skip(e, rule, note=""):
        skipped.append({"id": e["id"], "time_utc": e["date"], "country": e["country"], "name": e["name"],
                        "impact": e["impact"], "rule": rule, "note": note})

    for e in events:
        name_l = e["name"].lower()
        if e.get("allDay"):
            skip(e, "R1_holiday")
        elif e["country"] not in tracked:
            skip(e, "R2_untracked_economy")
        elif any(p in name_l for p in r4_patterns):
            skip(e, "R4_auction_or_routine")
        elif "speech" in name_l and not any(k in name_l for k in r5_keep):
            skip(e, "R5_minor_speaker", "folded into the central bank's main story")
        else:
            kept.append(e)

    # --- cluster companions: same country + theme + day, within 90 minutes of the first release
    themes = cfg["cluster_themes"]
    by_key = defaultdict(list)
    for e in sorted(kept, key=lambda x: x["date"]):
        t = parse_utc(e["date"])
        theme = _theme(e.get("category", ""), e["name"], themes)
        by_key[(e["country"], theme, t.date())].append((t, e))

    clusters = []
    for (country, theme, day), items in by_key.items():
        groups: list[list] = []
        for t, e in items:
            if groups and (t - groups[-1][0][0]) <= dt.timedelta(minutes=90):
                groups[-1].append((t, e))
            else:
                groups.append([(t, e)])
        for g in groups:
            rel = [e for _, e in g]
            max_imp = max(e["impact"] for e in rel)
            anchor_t = g[0][0]
            # headline release: highest impact, prefer one with a forecast, then the decision itself
            head = sorted(rel, key=lambda e: (-e["impact"], "decision" not in e["name"].lower(),
                                              "crude oil stocks" not in e["name"].lower(),
                                              not e.get("forecast"), e["date"]))[0]
            label = COUNTRY_LABEL.get(country, country)
            title = f"{label} {head['name']}"
            if theme == "inflation" and country == "united-states":
                title = "US CPI"
            cid = re.sub(r"[^a-z0-9]+", "-", f"{label}-{theme}-{anchor_t:%m%d-%H%M}".lower()).strip("-")
            cluster = {
                "id": cid, "country": country, "currency": tracked[country], "theme": theme,
                "title": title, "time_utc": anchor_t.strftime("%Y-%m-%d %H:%M"),
                "time_et": fmt_et(anchor_t), "time_gmt": fmt_gmt(anchor_t), "day_label": fmt_day(anchor_t),
                "max_impact": max_imp,
                "releases": [{"id": e["id"], "name": e["name"], "impact": e["impact"],
                              "forecast": e.get("forecast") or "", "previous": e.get("previous") or "",
                              "reference": e.get("reference") or "",
                              "direction": direction(e.get("forecast") or "", e.get("previous") or ""),
                              "time_utc": parse_utc(e["date"]).strftime("%H:%M")} for e in rel],
            }
            if max_imp < 2:
                for e in rel:
                    skip(e, "R3_low_impact")
                continue
            if len(rel) > 1:
                cluster["merged_note"] = f"R6_companion_release: {len(rel)} releases merged"
            clusters.append(cluster)

    clusters.sort(key=lambda c: c["time_utc"])
    rule_counts = defaultdict(int)
    for s in skipped:
        rule_counts[s["rule"]] += 1
    merged = sum(len(c["releases"]) - 1 for c in clusters)
    result = {"clusters": clusters, "skipped": skipped, "rule_counts": dict(rule_counts),
              "releases_in": len(events), "releases_merged": merged,
              "rules": {k: v["description"] for k, v in cfg["rules"].items()}}
    ctx.save("01_filter.json", result)
    ctx.log("filter", f"{len(events)} releases -> {len(clusters)} candidate events "
                      f"({len(skipped)} skipped by rule, {merged} merged as companions)",
            rule_counts=dict(rule_counts))
    return result

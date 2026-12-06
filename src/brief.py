"""Step 4 — Fact brief per selected event.

Code shortlists the analyst articles most related to the event; the model picks the best one or two and
extracts facts WITH an exact supporting quote; code then verifies each quote really appears in the
article and drops any fact whose quote cannot be found. Writers may only use facts that survive.
"""
from __future__ import annotations

import re

from common import RunContext
from llm import LLM

SLUGS = {
    "EUR/USD": ["eur-usd"], "GBP/USD": ["gbp-usd"], "USD/JPY": ["usd-jpy"], "USD/CHF": ["usd-chf"],
    "USD/CAD": ["usd-cad"], "AUD/USD": ["aud-usd"], "NZD/USD": ["nzd-usd"], "USD/CNH": ["usd-cnh"],
    "DXY (US Dollar Index)": ["dxy", "usdx"], "Gold (XAU/USD)": ["gold", "xau-usd"],
    "Silver (XAG/USD)": ["silver"], "WTI Oil": ["wti-crude-oil"], "Brent Oil": ["brent-crude-oil"],
    "Natural Gas": ["natural-gas"], "S&P 500": ["spx", "us500-usd"], "Nasdaq 100": ["tech100-usd", "ndx"],
    "Dow Jones": ["us30-usd"], "DAX": ["de30-eur"], "FTSE 100": ["uk100-gbp"], "Nikkei 225": ["jp225-usd"],
    "ASX 200": ["au200-aud"], "US 10-Year Yield": ["us10y"], "Bitcoin": ["bitcoin"], "Ethereum": ["ethereum"],
}
KEYWORDS = {
    "USD": ["fed", "fomc", "powell", "dollar", "treasury", "yield", "cpi", "inflation", "jobs", "payroll", "nfp", "rate"],
    "EUR": ["ecb", "euro", "lagarde", "eurozone"], "GBP": ["boe", "pound", "sterling", "bailey", "uk "],
    "JPY": ["boj", "yen", "japan", "ueda"], "AUD": ["rba", "aussie", "australia"],
    "NZD": ["rbnz", "kiwi", "new zealand"], "CAD": ["boc", "loonie", "canada", "canadian"],
    "CHF": ["snb", "franc", "swiss"], "CNY": ["china", "yuan", "pboc", "chinese"],
}


def _norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", s).strip()


def shortlist(event: dict, articles: list[dict], k: int = 5) -> list[dict]:
    want = {s for i in event.get("instruments", []) for s in SLUGS.get(i, [])}
    kws = KEYWORDS.get(event["currency"], [])
    scored = []
    for a in articles:
        slugs = {i.get("slug") for i in a["instruments"]}
        title = a["title"].lower()
        body = a["body"][:1500].lower()
        score = 3 * len(want & slugs) + 2 * sum(k in title for k in kws) + sum(k in body for k in kws) * 0.5
        if score > 0:
            scored.append((score, a["published_utc"], a))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)   # best match first, newest first on ties
    return [a for _, _, a in scored[:k]]


def run(ctx: RunContext, llm: LLM, ranking: dict, articles: list[dict]) -> dict:
    briefs = {}
    for ev in ranking["events"]:
        if ev["tier"] == "skip":
            continue
        cands = shortlist(ev, articles)
        mock = {"chosen_article_ids": [cands[0]["id"]] if cands else [],
                "facts": [{"fact": "mock fact", "article_id": cands[0]["id"],
                           "quote": cands[0]["body"][:60]}] if cands else []}
        data, rec = llm.call(f"brief_{ev['id']}", "02_build_brief.md", role="writer", temperature=0.1,
                             mock_response=mock, event=ev, articles=cands)
        by_id = {a["id"]: a for a in cands}
        kept, dropped = [], []
        for f in data.get("facts", []):
            if not isinstance(f, dict):           # Flash-Lite once put a bare id in the list (run 4)
                dropped.append({"fact": str(f), "reason": "malformed item in model output"})
                continue
            a = by_id.get(f.get("article_id"))
            if a and f.get("quote") and _norm(f["quote"]) in _norm(a["body"]):
                f["as_of"] = a["published_utc"][:10]      # facts carry their date (added after run 5)
                kept.append(f)
            else:
                dropped.append({**f, "reason": "quote not found in article text" if a else "unknown article id"})
        chosen = [i for i in data.get("chosen_article_ids", []) if isinstance(i, int) and i in by_id]
        link = by_id[chosen[0]]["url"] if chosen else None
        briefs[ev["id"]] = {"event_id": ev["id"], "candidates": [{"id": a["id"], "title": a["title"]} for a in cands],
                            "chosen_article_ids": chosen, "link": link, "facts": kept, "dropped_facts": dropped,
                            "llm_call": rec["n"]}
        ctx.log("brief", f"{ev['id']}: {len(kept)} verified facts, {len(dropped)} dropped",
                dropped=[d["reason"] for d in dropped])
    ctx.save("03_briefs.json", briefs)
    return briefs

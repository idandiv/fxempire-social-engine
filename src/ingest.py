"""Step 1 — Ingest. Pulls the week's economic calendar and the analysts' recent articles from FXEmpire.

No AI here: inputs are fetched as-is and frozen into the run folder, so every later step can be checked
against exactly what the system saw.
"""
from __future__ import annotations

import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from common import ROOT, UTC, RunContext

BASE = "https://www.fxempire.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; fxempire-social-engine/1.0; home-assignment prototype)",
    "Accept": "application/json, text/html",
}


def _get(url: str, **params):
    r = requests.get(url, params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r


def fetch_calendar(week_from: dt.date, week_to: dt.date) -> list[dict]:
    events, seen = [], set()
    for page in range(1, 40):
        params = dict(page=page, timezone="UTC", dateFrom=week_from.isoformat(),
                      dateTo=week_to.isoformat(), impact="1,2,3")
        if page == 1:
            params["firstCall"] = "true"
        data = _get(f"{BASE}/api/v1/en/economic-calendar", **params).json()
        for day in data.get("calendar", []):
            for e in day.get("events", []):
                if e["id"] in seen:          # all-day items repeat on every page
                    continue
                seen.add(e["id"])
                events.append(e)
        if data.get("last") is True or not data.get("calendar"):
            break
    return events


def _article_body(url: str) -> str:
    # The pages are served as "text/html" with no charset, so requests guessed Latin-1 and turned every
    # curly apostrophe into "â€™" (seen in run 1). Decode the bytes as UTF-8 explicitly.
    html = _get(url).content.decode("utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    paras, seen = [], set()
    for el in soup.select("article p, article li"):
        t = " ".join(el.get_text(" ", strip=True).split())
        if len(t) > 30 and t not in seen:
            seen.add(t)
            paras.append(t)
    return "\n".join(paras)


def fetch_articles(since: dt.datetime, max_pages: int = 4) -> list[dict]:
    items = []
    for page in range(1, max_pages + 1):
        data = _get(f"{BASE}/api/v1/en/articles/hub/forecasts", size=50, page=page).json()
        batch = data.get("articles", [])
        items.extend(batch)
        if not batch or dt.datetime.fromtimestamp(batch[-1]["timestamp"] / 1000, UTC) < since:
            break
    items = [a for a in items if dt.datetime.fromtimestamp(a["timestamp"] / 1000, UTC) >= since]

    def build(a):
        url = BASE + a["articleUrl"]
        try:
            body = _article_body(url)
        except Exception as e:  # one bad page must not kill the run
            body = f"[body not fetched: {e}]"
        return {
            "id": a["id"],
            "published_utc": dt.datetime.fromtimestamp(a["timestamp"] / 1000, UTC).isoformat(),
            "title": a["title"],
            "author": (a.get("author") or {}).get("name", ""),
            "url": url,
            "tags": a.get("tags", []),
            "instruments": [{"slug": p.get("slug"), "type": p.get("type")} for p in a.get("prices", [])],
            "body": body,
        }

    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(build, items))


def load_fixture() -> tuple[list[dict], list[dict]]:
    """Offline sample used by tests and mock runs (never by the real weekly run)."""
    fx = ROOT / "tests" / "fixtures"
    events = []
    for line in (fx / "calendar_sample.tsv").read_text().splitlines():
        if not line.strip():
            continue
        i, when, imp, country, name, fc, prev, ref, allday, cat = line.split("|")
        events.append({"id": int(i), "date": when.replace(" ", "T") + ":00Z", "impact": int(imp),
                       "country": country, "name": name, "forecast": fc, "previous": prev,
                       "reference": ref, "allDay": allday == "A", "category": cat})
    articles = json.loads((fx / "articles_sample.json").read_text())
    return events, articles


def run(ctx: RunContext, offline: bool = False) -> dict:
    import os
    if os.getenv("INPUTS_FROM"):              # replay a saved run's inputs (offline testing on real data)
        d = Path(os.environ["INPUTS_FROM"]) / "00_inputs"
        events = json.loads((d / "calendar_events.json").read_text())
        articles = json.loads((d / "articles.json").read_text())
        source = f"replay of {d.parent.name}"
    elif offline:
        events, articles = load_fixture()
        source = "fixture"
    else:
        events = fetch_calendar(ctx.week_from, ctx.week_to)
        since = dt.datetime.combine(ctx.week_from - dt.timedelta(days=7), dt.time(), UTC)
        articles = fetch_articles(since)
        source = "live fxempire.com"
    ctx.save("00_inputs/calendar_events.json", events)
    ctx.save("00_inputs/articles.json", articles)
    ctx.log("ingest", f"{len(events)} calendar events, {len(articles)} analyst articles ({source})",
            events=len(events), articles=len(articles), source=source)
    return {"events": events, "articles": articles, "source": source}

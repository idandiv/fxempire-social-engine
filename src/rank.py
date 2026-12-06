"""Step 3 — AI ranking. The model scores each candidate event and assigns a tier; code then enforces
the whitelist of instruments and the hard caps, and records every correction it had to make."""
from __future__ import annotations

from common import RunContext, load_yaml
from llm import LLM


def _mock(clusters):
    out = []
    for c in clusters:
        hero = c["max_impact"] >= 3 and c["currency"] in ("USD",)
        out.append({"cluster_id": c["id"], "score": 9 if hero else (6 if c["max_impact"] >= 3 else 3),
                    "tier": "hero" if hero else ("support" if c["max_impact"] >= 3 else "skip"),
                    "instruments": ["EUR/USD", "Gold (XAU/USD)", "Made Up Index"],
                    "why": "mock", "what_to_watch": "mock", "skip_reason": "" if hero else "mock"})
    return {"events": out}


def run(ctx: RunContext, llm: LLM, filtered: dict, articles: list[dict]) -> dict:
    cfg = load_yaml("rules.yaml")
    clusters = filtered["clusters"]
    whitelist = cfg["instrument_whitelist"]
    caps = cfg["caps"]
    headlines = sorted(articles, key=lambda a: a["published_utc"], reverse=True)[:45]
    headlines = [{"published_utc": a["published_utc"], "title": a["title"], "author": a["author"],
                  "instruments": [i["slug"] for i in a["instruments"] if i.get("slug")]} for a in headlines]

    data, rec = llm.call("rank", "01_rank_events.md", role="rank", temperature=0.2,
                         mock_response=_mock(clusters),
                         week_from=ctx.week_from.isoformat(), week_to=ctx.week_to.isoformat(),
                         headlines=headlines, clusters=clusters, whitelist=whitelist,
                         hero_max=caps["hero_events_max"], support_max=caps["support_events_max"])

    corrections = []
    by_id = {c["id"]: c for c in clusters}
    ranked = {}
    for ev in data.get("events", []):
        cid = ev.get("cluster_id")
        if cid not in by_id:
            corrections.append(f"model returned unknown event id '{cid}' -> ignored")
            continue
        def canon(i):   # "DXY" -> "DXY (US Dollar Index)", "Gold" -> "Gold (XAU/USD)" (run 4)
            if i in whitelist:
                return i
            for w in whitelist:
                if str(i).lower() == w.split(" (")[0].lower():
                    return w
            return None
        given = [i for i in ev.get("instruments", []) if isinstance(i, str)]
        bad = [i for i in given if canon(i) is None]
        if bad:
            corrections.append(f"{cid}: instruments not on whitelist removed: {bad}")
        ev["instruments"] = list(dict.fromkeys(canon(i) for i in given if canon(i)))[:3]
        ranked[cid] = ev
    for cid in by_id:
        if cid not in ranked:
            corrections.append(f"{cid}: model did not rank this event -> skipped")
            ranked[cid] = {"cluster_id": cid, "score": 0, "tier": "skip", "instruments": [],
                           "why": "", "what_to_watch": "", "skip_reason": "not ranked by model"}

    # enforce caps: keep the highest scores, demote the rest one tier
    for tier, cap, demote_to in (("hero", caps["hero_events_max"], "support"),
                                 ("support", caps["support_events_max"], "skip")):
        items = sorted([e for e in ranked.values() if e["tier"] == tier], key=lambda e: -e["score"])
        for e in items[cap:]:
            corrections.append(f"{e['cluster_id']}: {tier} cap of {cap} exceeded -> demoted to {demote_to}")
            e["tier"] = demote_to
            if demote_to == "skip":
                e["skip_reason"] = e.get("skip_reason") or f"below the top {cap} support events this week"

    # Code check on the ranking text itself (added after run 1): numbers must exist in the inputs, and the
    # wording must not contradict the computed direction of the numbers.
    from checks import _numbers
    from filter_rules import _num
    head_nums = set().union(*[_numbers(h["title"]) for h in headlines]) if headlines else set()
    for cid, ev in ranked.items():
        if ev["tier"] == "skip":
            continue
        c = by_id[cid]
        text = f"{ev.get('why', '')} {ev.get('what_to_watch', '')}"
        src = set()
        for r in c["releases"]:
            src |= _numbers(f"{r['name']} {r['forecast']} {r['previous']} {r['reference']}")
        unknown = _numbers(text) - src - head_nums - {f"{i:g}" for i in range(0, 13)} - {"25", "50", "100", "500"}
        if unknown:
            corrections.append(f"{cid}: numbers in the ranking text not found in the inputs: {sorted(unknown)} (flagged for the editor)")
        low = text.lower()
        checks = (("deflation", lambda n: "yoy" in n and any(k in n for k in ("inflation", "ppi", "cpi"))),
                  ("contraction", lambda n: "gdp" in n and "price" not in n and "deflator" not in n))
        for word, is_measure in checks:
            if word not in low:
                continue
            vals = [(r["name"], _num(r["forecast"])) for r in c["releases"] if is_measure(r["name"].lower())]
            vals = [(n, v) for n, v in vals if v is not None]
            if vals and all(v > 0 for _, v in vals):
                corrections.append(f"{cid}: says '{word}' but every forecast it refers to is positive "
                                   f"({', '.join(f'{n} {v:g}%' for n, v in vals)}) -> flagged for the editor, "
                                   f"and the sentence is not passed on to the writers")
                ev["why_flagged"] = ev.get("why", "")
                ev["why"] = ""          # a flagged sentence must not travel into the brief and the posts

    events = []
    for c in clusters:
        merged = {**c, **ranked[c["id"]]}
        events.append(merged)
    events.sort(key=lambda e: (-e["score"], e["time_utc"]))
    result = {"events": events, "corrections": corrections, "model": rec.get("model"),
              "llm_call": rec["n"]}
    ctx.save("02_ranking.json", result)
    tiers = {t: sum(1 for e in events if e["tier"] == t) for t in ("hero", "support", "skip")}
    ctx.log("rank", f"tiers {tiers}; {len(corrections)} code corrections", corrections=corrections)
    return result

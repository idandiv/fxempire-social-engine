"""Builds the public results page (GitHub Pages) from the run folders. Pure rendering, no logic decisions."""
from __future__ import annotations

import json
import os
import shutil
from collections import OrderedDict
from pathlib import Path

import markdown
from jinja2 import Environment, FileSystemLoader, select_autoescape

from common import CONFIG, PROMPTS, ROOT, RUNS, read_json
from llm import load_prompt

SITE = ROOT / "site"


def _md(path: Path) -> str | None:
    if not path.exists():
        return None
    return markdown.markdown(path.read_text(encoding="utf-8"), extensions=["tables", "fenced_code"])


def _x_len(text: str) -> int:
    return len(text.replace("{LINK}", "")) + (23 if "{LINK}" in text else 0)


def render_run(run_dir: Path, history: list[dict], out_path: Path, raw_base: str) -> None:
    s = read_json(run_dir / "summary.json")
    f = read_json(run_dir / "01_filter.json")
    rank = read_json(run_dir / "02_ranking.json")
    briefs = read_json(run_dir / "03_briefs.json")
    sched = read_json(run_dir / "04_schedule.json")
    content = read_json(run_dir / "05_content.json")
    articles = {a["id"]: a for a in read_json(run_dir / "00_inputs" / "articles.json")}
    log = [json.loads(l) for l in (run_dir / "run_log.jsonl").read_text().splitlines() if l.strip()]

    events = rank["events"]
    heroes = [e for e in events if e["tier"] == "hero"]
    supports = [e for e in events if e["tier"] == "support"]
    skips = [e for e in events if e["tier"] == "skip"]
    by_id = {e["id"]: e for e in events}

    featured_id = os.getenv("FEATURED_EVENT") or (heroes[0]["id"] if heroes else None)
    featured = by_id.get(featured_id)
    items = content["items"]
    fx = next((i for i in items if i["event_id"] == featured_id and i["type"] == "x_posts"), None)
    fs = next((i for i in items if i["event_id"] == featured_id and i["type"] == "video_script"), None)
    if not (fx and fs):
        featured = None
    others = [dict(i, ev=by_id[i["event_id"]]) for i in items if i["event_id"] != featured_id]

    calls = []
    for p in sorted((run_dir / "llm_calls").glob("*.json")):
        c = read_json(p)
        u = c.get("usage") or {}
        calls.append({"n": c["n"], "file": p.name, "step": c["step"], "model": c.get("model"),
                      "tin": u.get("promptTokenCount", "–"), "tout": u.get("candidatesTokenCount", "–"),
                      "latency_s": c.get("latency_s", 0), "prompt_file": c["prompt_file"], "prompt_sha": c["prompt_sha"]})

    sched_by_day = OrderedDict()
    for r in sched["slots"]:
        sched_by_day.setdefault(r["day"], []).append(r)

    def slot_time(eid, slot):
        for r in sched["slots"]:
            if r["event_id"] == eid and r["slot"] == slot:
                return f"{r['et']} ET"
        return "–"

    prompts = []
    for p in sorted(PROMPTS.glob("*.md")):
        _, _, sha = load_prompt(p.name)
        prompts.append({"name": f"prompts/{p.name}", "sha": sha, "text": p.read_text(encoding="utf-8")})

    rank_model = next((c["model"] for c in calls if c["step"] == "rank"), "Gemini")
    writer_model = next((c["model"] for c in calls if c["step"].startswith(("x_posts", "video_script"))), "Gemini")
    critic_model = next((c["model"] for c in calls if c["step"].startswith("critic")), "Gemini")
    fbrief = briefs.get(featured_id, {}) if featured else {}
    link = fbrief.get("link") or ""

    env = Environment(loader=FileSystemLoader(str(ROOT / "src")), autoescape=select_autoescape(["html"]))
    html = env.get_template("site_template.html").render(
        s=s, f=f, rank=rank, sched=sched, heroes=heroes, supports=supports, skips=skips,
        featured=featured, fx=fx, fs=fs, fbrief=fbrief, others=others, calls=calls, log=log,
        sched_by_day=list(sched_by_day.items()), prompts=prompts,
        voice=(CONFIG / "voice.md").read_text(encoding="utf-8"),
        docs={"wrong": _md(ROOT / "docs" / "what_went_wrong.md"), "day30": _md(ROOT / "docs" / "day30.md")},
        history=history, raw_base=raw_base,
        raw_files=["summary.json", "run_log.jsonl", "00_inputs/calendar_events.json", "00_inputs/articles.json",
                   "01_filter.json", "02_ranking.json", "03_briefs.json", "04_schedule.json", "05_content.json"],
        week_label=f"{s['week_from']} to {s['week_to']}", writer_model=writer_model, critic_model=critic_model, rank_model=rank_model,
        x_len=_x_len, slot_time=slot_time, brief_link_short=("fxempire.com/…/" + link.rsplit("-", 1)[-1]) if link else "",
        article_url=lambda i: articles.get(i, {}).get("url", "#"),
        words=lambda sc: len(" ".join(b.get("say", "") for b in sc.get("beats", [])).split()),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")


def main():
    if SITE.exists():
        shutil.rmtree(SITE)
    SITE.mkdir()
    runs = sorted([d for d in RUNS.iterdir() if d.is_dir() and (d / "05_content.json").exists()]) if RUNS.exists() else []
    if not runs:
        (SITE / "index.html").write_text("<!DOCTYPE html><meta charset='utf-8'><title>FXEmpire Social Engine</title>"
                                         "<p style='font-family:sans-serif;padding:24px'>No completed run yet.</p>")
        print("site built: no runs yet")
        return
    if os.getenv("SITE_INCLUDE_MOCK") != "1":
        runs = [d for d in runs if read_json(d / "summary.json").get("mode") == "live"] or runs
    latest_file = RUNS / "latest.json"
    latest = read_json(latest_file)["run_id"] if latest_file.exists() else runs[-1].name
    history = []
    for d in runs:
        s = read_json(d / "summary.json")
        note = (d / "note.txt").read_text().strip() if (d / "note.txt").exists() else ""
        history.append({"run_id": d.name, "status": s["status"], "llm_calls": s["llm_calls"], "note": note,
                        "page": f"runs/{d.name}.html"})
        shutil.copytree(d, SITE / "runs" / d.name)
    for d in runs:
        render_run(d, history, SITE / "runs" / f"{d.name}.html", raw_base=d.name)
    render_run(RUNS / latest, history, SITE / "index.html", raw_base=f"runs/{latest}")
    (SITE / ".nojekyll").write_text("")
    print(f"site built: {len(runs)} run(s), latest = {latest}")


if __name__ == "__main__":
    main()

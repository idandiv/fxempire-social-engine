"""Steps 6-7 — Write content, then check it twice before a human sees it.

writer model -> code checks -> critic model (a different model) -> code checks again on the revision
-> status: 'ready_for_review' or 'needs_attention'. Nothing is ever auto-published.
"""
from __future__ import annotations

import json

import datetime as dt

from checks import run_checks
from common import ET, UTC, RunContext, read_text, CONFIG
from llm import LLM


def _mock_x(ev):
    return {"preview_post": f"📅 {ev['title']} at {ev['time_et']} ET. Forecast vs previous decides the move. Watch {', '.join(ev['instruments'])}. {{LINK}}",
            "reaction_posts": {k: f"{ev['title']} came in at {{ACTUAL}} ({k} forecast)." for k in ("above", "inline", "below")}}


def _mock_script(ev):
    say = "This number could move the dollar more than anything else this week, so here is what to watch. " * 2
    return {"title": ev["title"], "beats": [{"time": t, "say": say, "on_screen": ev["title"], "editor_note": "chart"}
                                           for t in ("0-3s", "3-15s", "15-28s", "28-40s", "40-45s")],
            "caption": "mock", "hashtags": ["#mock"]}


def _shape_ok(content_type: str, c) -> bool:
    if not isinstance(c, dict):
        return False
    if content_type == "x_posts":
        rp = c.get("reaction_posts")
        return isinstance(c.get("preview_post"), str) and isinstance(rp, dict) and \
            set(rp) >= {"above", "inline", "below"} and all(isinstance(v, str) for v in rp.values())
    beats = c.get("beats")
    return isinstance(beats, list) and all(isinstance(b, dict) and isinstance(b.get("say"), str) for b in beats)


def _publish(ev: dict, sched: dict, slot: str) -> tuple[str, dict]:
    """When this piece goes out, in words, so writer and critic get time references right (added after run 5,
    where a video published the day before said 'today' and 'in a few hours')."""
    T = dt.datetime.strptime(ev["time_utc"], "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    row = next((r for r in sched["slots"] if r["event_id"] == ev["id"] and r["slot"] == slot), None)
    if not row:
        return "time not scheduled", {}
    P = dt.datetime.strptime(row["time_utc"], "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    hours = (T - P).total_seconds() / 3600
    same_day = P.astimezone(ET).date() == T.astimezone(ET).date()
    rel = (f"{round(hours * 60)} minutes before the release" if hours < 2 else f"about {round(hours)} hours before the release")
    rel += ", same day (New York time)" if same_day else f", the release is on {T.astimezone(ET):%A} (New York time)"
    text = f"{P.astimezone(ET):%A %b %-d, %-I:%M %p} ET ({P:%H:%M} GMT): {rel}."
    note = "Reaction posts are posted 3 minutes after the release." if slot == "x_preview" else ""
    return (text + (" " + note if note else "")), {"same_day": same_day, "hours_before": round(hours, 1)}


def _one(ctx, llm, ev, brief, content_type, prompt, mock, voice, sched):
    publish, pub_meta = _publish(ev, sched, "x_preview" if content_type == "x_posts" else "tiger_preview")
    draft, rec = llm.call(f"{content_type}_{ev['id']}", prompt, role="writer", temperature=0.7,
                          mock_response=mock, event=ev, brief=brief, voice=voice, publish=publish)
    if not _shape_ok(content_type, draft):     # one retry if the writer broke the JSON shape
        ctx.log("content", f"{content_type} {ev['id']}: malformed writer output, asking again")
        draft, rec = llm.call(f"{content_type}_{ev['id']}_retry", prompt, role="writer", temperature=0.4,
                              mock_response=mock, event=ev, brief=brief, voice=voice, publish=publish)
    if not _shape_ok(content_type, draft):
        draft = {"preview_post": "", "reaction_posts": {"above": "", "inline": "", "below": ""}} \
            if content_type == "x_posts" else {"title": "", "beats": [], "caption": "", "hashtags": []}
    code_issues = run_checks(content_type, draft, ev, brief, pub_meta)
    critic_in = {k: v for k, v in draft.items() if not k.startswith("_")}
    review, crec = llm.call(f"critic_{content_type}_{ev['id']}", "05_critic.md", role="critic", temperature=0.1,
                            mock_response={"verdict": "pass", "issues": [], "revised": None},
                            event=ev, brief=brief, content_type=content_type, publish=publish,
                            content=json.dumps(critic_in, indent=2, ensure_ascii=False),
                            code_checks=[f"{i['check']}: {i['detail']}" for i in code_issues] or ["all passed"])
    final = draft
    if review.get("verdict") in ("revise", "block") and _shape_ok(content_type, review.get("revised")):
        final = review["revised"]
    if not isinstance(review.get("issues"), list):
        review["issues"] = []
    review["issues"] = [i for i in review["issues"] if isinstance(i, dict)]
    final_issues = run_checks(content_type, final, ev, brief, pub_meta)
    blocked = review.get("verdict") == "block"
    status = "needs_attention" if (final_issues or blocked) else "ready_for_review"
    ctx.log("content", f"{content_type} {ev['id']}: draft {len(code_issues)} code issues, critic "
                       f"'{review.get('verdict')}' ({len(review.get('issues', []))} issues), final -> {status}")
    return {"event_id": ev["id"], "type": content_type, "draft": draft, "draft_code_issues": code_issues,
            "critic": review, "final": final, "final_code_issues": final_issues, "status": status,
            "writer_model": rec.get("model"), "critic_model": crec.get("model"),
            "llm_calls": [rec["n"], crec["n"]], "publish": publish,
            "human_review": {"status": "pending", "edits": []}}


def run(ctx: RunContext, llm: LLM, ranking: dict, briefs: dict, sched: dict) -> dict:
    voice = read_text(CONFIG / "voice.md")
    items = []
    for ev in ranking["events"]:
        if ev["tier"] == "skip":
            continue
        brief = briefs[ev["id"]]
        items.append(_one(ctx, llm, ev, brief, "x_posts", "03_write_x_posts.md", _mock_x(ev), voice, sched))
        if ev["tier"] == "hero":
            items.append(_one(ctx, llm, ev, brief, "video_script", "04_write_video_script.md", _mock_script(ev), voice, sched))
    result = {"items": items}
    ctx.save("05_content.json", result)
    return result

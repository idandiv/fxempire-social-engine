"""Steps 6-7 — Write content, then check it twice before a human sees it.

writer model -> code checks -> critic model (a different model) -> code checks again on the revision
-> status: 'ready_for_review' or 'needs_attention'. Nothing is ever auto-published.
"""
from __future__ import annotations

import json

from checks import run_checks
from common import RunContext, read_text, CONFIG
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


def _one(ctx, llm, ev, brief, content_type, prompt, mock, voice):
    draft, rec = llm.call(f"{content_type}_{ev['id']}", prompt, role="writer", temperature=0.7,
                          mock_response=mock, event=ev, brief=brief, voice=voice)
    if not _shape_ok(content_type, draft):     # one retry if the writer broke the JSON shape
        ctx.log("content", f"{content_type} {ev['id']}: malformed writer output, asking again")
        draft, rec = llm.call(f"{content_type}_{ev['id']}_retry", prompt, role="writer", temperature=0.4,
                              mock_response=mock, event=ev, brief=brief, voice=voice)
    if not _shape_ok(content_type, draft):
        draft = {"preview_post": "", "reaction_posts": {"above": "", "inline": "", "below": ""}} \
            if content_type == "x_posts" else {"title": "", "beats": [], "caption": "", "hashtags": []}
    code_issues = run_checks(content_type, draft, ev, brief)
    critic_in = {k: v for k, v in draft.items() if not k.startswith("_")}
    review, crec = llm.call(f"critic_{content_type}_{ev['id']}", "05_critic.md", role="critic", temperature=0.1,
                            mock_response={"verdict": "pass", "issues": [], "revised": None},
                            event=ev, brief=brief, content_type=content_type,
                            content=json.dumps(critic_in, indent=2, ensure_ascii=False),
                            code_checks=[f"{i['check']}: {i['detail']}" for i in code_issues] or ["all passed"])
    final = draft
    if review.get("verdict") in ("revise", "block") and _shape_ok(content_type, review.get("revised")):
        final = review["revised"]
    if not isinstance(review.get("issues"), list):
        review["issues"] = []
    review["issues"] = [i for i in review["issues"] if isinstance(i, dict)]
    final_issues = run_checks(content_type, final, ev, brief)
    blocked = review.get("verdict") == "block"
    status = "needs_attention" if (final_issues or blocked) else "ready_for_review"
    ctx.log("content", f"{content_type} {ev['id']}: draft {len(code_issues)} code issues, critic "
                       f"'{review.get('verdict')}' ({len(review.get('issues', []))} issues), final -> {status}")
    return {"event_id": ev["id"], "type": content_type, "draft": draft, "draft_code_issues": code_issues,
            "critic": review, "final": final, "final_code_issues": final_issues, "status": status,
            "writer_model": rec.get("model"), "critic_model": crec.get("model"),
            "llm_calls": [rec["n"], crec["n"]], "human_review": {"status": "pending", "edits": []}}


def run(ctx: RunContext, llm: LLM, ranking: dict, briefs: dict) -> dict:
    voice = read_text(CONFIG / "voice.md")
    items = []
    for ev in ranking["events"]:
        if ev["tier"] == "skip":
            continue
        brief = briefs[ev["id"]]
        items.append(_one(ctx, llm, ev, brief, "x_posts", "03_write_x_posts.md", _mock_x(ev), voice))
        if ev["tier"] == "hero":
            items.append(_one(ctx, llm, ev, brief, "video_script", "04_write_video_script.md", _mock_script(ev), voice))
    result = {"items": items}
    ctx.save("05_content.json", result)
    return result

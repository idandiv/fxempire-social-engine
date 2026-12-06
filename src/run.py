"""Weekly run: calendar + articles in, a week of reviewed-but-unpublished social content out.

    python src/run.py            # live: FXEmpire data + Gemini (needs GEMINI_API_KEY)
    python src/run.py --mock     # offline: fixture data + canned model answers (tests the plumbing)
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import traceback

import brief as brief_step
import content as content_step
import filter_rules
import ingest
import rank as rank_step
import schedule as schedule_step
from common import RUNS, UTC, RunContext, env_week_from, write_json
from llm import LLM, CRITIC_MODELS, WRITER_MODELS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true", help="fixture data + canned model output")
    args = ap.parse_args()

    week_from = env_week_from() if not args.mock else dt.date(2026, 12, 7)
    ctx = RunContext(week_from, mode="mock" if args.mock else "live")
    ctx.log("start", f"run {ctx.run_id} for week {ctx.week_from} -> {ctx.week_to} ({ctx.mode})",
            writer_models=WRITER_MODELS, critic_models=CRITIC_MODELS)
    llm = LLM(ctx, mock=args.mock)
    status = "ok"
    try:
        data = ingest.run(ctx, offline=args.mock)
        filtered = filter_rules.run(ctx, data["events"])
        ranking = rank_step.run(ctx, llm, filtered, data["articles"])
        briefs = brief_step.run(ctx, llm, ranking, data["articles"])
        sched = schedule_step.run(ctx, ranking)
        content = content_step.run(ctx, llm, ranking, briefs, sched)
        ready = sum(1 for i in content["items"] if i["status"] == "ready_for_review")
        ctx.log("done", f"{len(content['items'])} content items: {ready} ready for human review, "
                        f"{len(content['items']) - ready} need attention. Nothing was published.")
    except Exception as e:
        status = "failed"
        ctx.log("error", f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-2000:])
        raise
    finally:
        summary = {"run_id": ctx.run_id, "mode": ctx.mode, "status": status,
                   "week_from": ctx.week_from.isoformat(), "week_to": ctx.week_to.isoformat(),
                   "started_utc": ctx.started.isoformat(timespec="seconds"),
                   "finished_utc": dt.datetime.now(UTC).isoformat(timespec="seconds"),
                   "llm_usage": llm.usage, "llm_calls": ctx.llm_call_count,
                   "github_run_url": os.getenv("GITHUB_RUN_URL"), "repo_url": os.getenv("REPO_URL")}
        ctx.save("summary.json", summary)
        if ctx.mode == "live" and status == "ok":
            write_json(RUNS / "latest.json", {"run_id": ctx.run_id})


if __name__ == "__main__":
    main()

"""Step 5 — Posting schedule (code, no AI). Applies config/channels.yaml to the ranked events.
Timing has to be exact and repeatable, so it is never left to a model."""
from __future__ import annotations

import datetime as dt

from common import ET, LON, UTC, RunContext, load_yaml

DOW = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}


def _snap(t: dt.datetime, window, event_t: dt.datetime, before: bool) -> dt.datetime:
    if not window:
        return t
    h1, h2 = window
    if t.hour < h1:
        t = t.replace(hour=h1, minute=0)
    elif t.hour >= h2:
        t = t.replace(hour=h2, minute=0)
    if before and t >= event_t:              # never publish a preview after the release
        t = event_t - dt.timedelta(hours=2)
    if not before and t <= event_t:
        t = event_t + dt.timedelta(minutes=30)
    return t


def _row(t, slot, event=None):
    return {
        "time_utc": t.strftime("%Y-%m-%d %H:%M"),
        "day": t.strftime("%a %b %-d"),
        "et": t.astimezone(ET).strftime("%a %-I:%M %p"),
        "london": t.astimezone(LON).strftime("%a %H:%M"),
        "slot": slot["id"], "channels": slot["channels"], "format": slot["format"],
        "phase": "before" if slot.get("offset_min", 0) < 0 else ("after" if "offset_min" in slot else "weekly"),
        "event_id": event["id"] if event else None,
        "event_title": event["title"] if event else ("Week scorecard" if "scorecard" in slot["id"] else "Week ahead"),
    }


def run(ctx: RunContext, ranking: dict) -> dict:
    cfg = load_yaml("channels.yaml")
    rows = []
    for ev in ranking["events"]:
        if ev["tier"] == "skip":
            continue
        T = dt.datetime.strptime(ev["time_utc"], "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
        slots = cfg["hero_event_slots"] if ev["tier"] == "hero" else cfg["support_event_slots"]
        for s in slots:
            t = T + dt.timedelta(minutes=s["offset_min"])
            t = _snap(t, s.get("snap_to_window"), T, before=s["offset_min"] < 0)
            if "LinkedIn" in s["channels"] and t.weekday() >= 5:     # no LinkedIn at weekends
                t = (t + dt.timedelta(days=7 - t.weekday())).replace(hour=7, minute=0)
            rows.append(_row(t, s, ev))

    monday = dt.datetime.combine(ctx.week_from, dt.time(), UTC)
    for s in cfg["weekly_slots"]:
        d, hm = s["at"].split()
        h, m = map(int, hm.split(":"))
        offset = DOW[d] if d != "SUN" else -1          # Sunday = the evening before the week starts
        t = (monday + dt.timedelta(days=offset)).replace(hour=h, minute=m)
        rows.append(_row(t, s))

    # guard: minimum gap between two posts on the same channel
    gap = dt.timedelta(minutes=cfg["guards"]["min_gap_same_channel_min"])
    # Reaction posts are pinned to the release minute; everything else moves later to keep the gap.
    rows.sort(key=lambda r: r["time_utc"])
    last_by_channel: dict[str, dt.datetime] = {}
    moved = []
    for r in rows:
        t = dt.datetime.strptime(r["time_utc"], "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
        if r["slot"] != "x_reaction":
            for ch in r["channels"]:
                prev = last_by_channel.get(ch)
                if prev and t - prev < gap:
                    t = prev + gap
            if r["time_utc"] != t.strftime("%Y-%m-%d %H:%M"):
                moved.append(f"{r['slot']} for {r['event_title']} moved {r['time_utc']} -> {t:%Y-%m-%d %H:%M} "
                             f"(min {cfg['guards']['min_gap_same_channel_min']} min between posts on one channel)")
                r.update({k: v for k, v in _row(t, {"id": r["slot"], "channels": r["channels"],
                                                     "format": r["format"]}).items()
                          if k in ("time_utc", "day", "et", "london")})
        for ch in r["channels"]:
            last_by_channel[ch] = max(t, last_by_channel.get(ch, t))
    rows.sort(key=lambda r: r["time_utc"])
    result = {"slots": rows, "adjustments": moved, "rules_source": "config/channels.yaml"}
    ctx.save("04_schedule.json", result)
    ctx.log("schedule", f"{len(rows)} posts scheduled across the week; {len(moved)} moved by guard rules")
    return result

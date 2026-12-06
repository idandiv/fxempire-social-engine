"""Deterministic guardrails run on every piece of content before (and after) the AI critic.
Cheap, exact, and impossible to talk out of: lengths, banned phrases, and numbers with no source."""
from __future__ import annotations

import re

BANNED = [r"\bbuy\b", r"\bsell\b", r"\bgo long\b", r"\bgo short\b", r"\bentry\b", r"\btake profit\b",
          r"\bguarantee", r"\bwill (rise|fall|rally|crash|drop|surge|jump|soar)\b", r"\bto the moon\b",
          r"\bexplode", r"\binsane\b", r"\bcan't lose\b", r"\bsure thing\b", r"\bfree money\b"]

NUM = re.compile(r"(?<![\w{])[-+−]?[$€£¥]?\d[\d,]*(?:\.\d+)?(?:%|[KMBT]\b|bps\b)?")


def _numbers(text: str) -> set[str]:
    out = set()
    for m in NUM.findall(text):
        n = m.replace("−", "-").replace(",", "").lstrip("+$€£¥")
        n = n.rstrip("%").rstrip("KMBT").replace("bps", "")
        if n.startswith("-"):
            n = n[1:]
        try:
            v = float(n)
        except ValueError:
            continue
        out.add(f"{v:g}")
    return out


def allowed_numbers(event: dict, brief: dict) -> set[str]:
    src = [event.get("time_et", ""), event.get("time_gmt", ""), event.get("day_label", ""), event["title"]]
    for r in event["releases"]:
        src += [r["name"], r.get("forecast", ""), r.get("previous", ""), r.get("reference", ""), r.get("time_utc", "")]
    for f in brief.get("facts", []):
        src += [f["fact"], f.get("quote", "")]
    nums = set()
    for s in src:
        nums |= _numbers(s)
    nums |= {f"{i:g}" for i in range(0, 13)}          # small counts, clock hours, "2 scenarios"
    nums |= {"45", "24", "500", "100", "10", "30", "60"}  # format words: 45-second, S&P 500, Nasdaq 100, 10-year
    return nums


def content_text(content_type: str, c: dict) -> str:
    if content_type == "x_posts":
        return "\n".join([c.get("preview_post", "")] + list((c.get("reaction_posts") or {}).values()))
    if content_type == "video_script":
        return "\n".join(b.get("say", "") + " " + b.get("on_screen", "") for b in c.get("beats", [])) + "\n" + c.get("caption", "")
    return str(c)


TIME_SAME_DAY = r"\b(today|tonight|this (morning|afternoon|evening)|in (a few|a couple of|just a few|\d+) hours?|later today)\b"


def run_checks(content_type: str, c: dict, event: dict, brief: dict, pub: dict | None = None) -> list[dict]:
    issues = []
    text = content_text(content_type, c)
    pub = pub or {}
    if pub and not pub.get("same_day"):
        for m in re.finditer(TIME_SAME_DAY, text, re.I):
            issues.append({"check": "timing", "detail": f"'{m.group(0)}' but this goes out {pub.get('hours_before')} h before, on an earlier day"})
    if pub and pub.get("same_day") and re.search(r"\btomorrow\b", text, re.I):
        issues.append({"check": "timing", "detail": "'tomorrow' but the release is on the same day"})
    for pat in BANNED:
        for m in re.finditer(pat, text, re.I):
            issues.append({"check": "banned_phrase", "detail": f"'{m.group(0)}' (compliance)"})
    unknown = sorted(_numbers(text) - allowed_numbers(event, brief), key=lambda x: float(x))
    for n in unknown:
        issues.append({"check": "unsourced_number", "detail": f"{n} does not appear in the calendar data or the fact brief"})
    if content_type == "x_posts":
        p = c.get("preview_post", "")
        plen = len(p.replace("{LINK}", "")) + (23 if "{LINK}" in p else 0)   # X counts any link as 23 chars
        if plen > 280:
            issues.append({"check": "length", "detail": f"preview_post is {plen} chars incl. link (max 280)"})
        for k, v in (c.get("reaction_posts") or {}).items():
            if "{ACTUAL}" not in v:
                issues.append({"check": "placeholder", "detail": f"reaction '{k}' has no {{ACTUAL}} slot"})
            if len(v) > 260:
                issues.append({"check": "length", "detail": f"reaction '{k}' is {len(v)} chars (max 260)"})
        for post in [p] + list((c.get("reaction_posts") or {}).values()):
            if len(re.findall(r"#\w+", post)) > 2:
                issues.append({"check": "hashtags", "detail": "more than 2 hashtags in one post"})
    if content_type == "video_script":
        words = len(" ".join(b.get("say", "") for b in c.get("beats", [])).split())
        c["_word_count"] = words
        if not 95 <= words <= 130:
            issues.append({"check": "length", "detail": f"script is {words} spoken words; 45s needs ~105-120"})
        if len(c.get("beats", [])) != 5:
            issues.append({"check": "structure", "detail": f"{len(c.get('beats', []))} beats instead of 5"})
        last = (c.get("beats") or [{}])[-1].get("time", "")
        m = re.search(r"(\d+)\s*s?\s*$", str(last))
        if m and int(m.group(1)) > 46:
            issues.append({"check": "length", "detail": f"last beat ends at {m.group(1)}s; the video is 45s"})
        first = (c.get("beats") or [{}])[0].get("say", "").lower()
        if first.startswith(("hey", "hi ", "hello", "what's up", "welcome", "fxempire")):
            issues.append({"check": "hook", "detail": "opens with a greeting/brand instead of the stakes"})
    return issues

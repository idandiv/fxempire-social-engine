"""Shared helpers: paths, run context, logging, time formatting."""
from __future__ import annotations

import datetime as dt
import json
import os
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
PROMPTS = ROOT / "prompts"
RUNS = ROOT / "runs"

UTC = dt.timezone.utc
ET = ZoneInfo("America/New_York")
LON = ZoneInfo("Europe/London")


def load_yaml(name: str) -> dict:
    return yaml.safe_load((CONFIG / name).read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def parse_utc(s: str) -> dt.datetime:
    s = s.replace("Z", "+00:00")
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    return d.astimezone(UTC)


def fmt_et(d: dt.datetime) -> str:
    return d.astimezone(ET).strftime("%-I:%M %p")


def fmt_gmt(d: dt.datetime) -> str:
    return d.astimezone(UTC).strftime("%H:%M")


def fmt_day(d: dt.datetime) -> str:
    return d.astimezone(ET).strftime("%A %b %-d")


class RunContext:
    """Everything one pipeline run writes lives in runs/<run_id>/ so a run can be audited later."""

    def __init__(self, week_from: dt.date, mode: str):
        self.week_from = week_from
        self.week_to = week_from + dt.timedelta(days=6)
        self.mode = mode
        self.started = dt.datetime.now(UTC)
        self.run_id = f"{week_from.isoformat()}_{self.started.strftime('%Y%m%dT%H%M%SZ')}"
        self.dir = RUNS / self.run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.dir / "run_log.jsonl"
        self._t0 = time.time()
        self.llm_call_count = 0

    def log(self, step: str, message: str, **data) -> None:
        rec = {
            "t_utc": dt.datetime.now(UTC).isoformat(timespec="seconds"),
            "elapsed_s": round(time.time() - self._t0, 1),
            "step": step,
            "message": message,
        }
        if data:
            rec["data"] = data
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        print(f"[{rec['elapsed_s']:>7}s] {step:<10} {message}", flush=True)

    def save(self, name: str, data) -> Path:
        p = self.dir / name
        write_json(p, data)
        return p


def env_week_from(today: dt.date | None = None) -> dt.date:
    """Week to plan = the Monday after the run date (the system runs on Sunday).
    Can be pinned with WEEK_FROM=YYYY-MM-DD."""
    if os.getenv("WEEK_FROM"):
        return dt.date.fromisoformat(os.environ["WEEK_FROM"])
    today = today or dt.datetime.now(UTC).date()
    days_ahead = (7 - today.weekday()) % 7 or 7
    return today + dt.timedelta(days=days_ahead)

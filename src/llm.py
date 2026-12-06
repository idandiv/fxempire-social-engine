"""Thin Gemini client (REST, free tier) with JSON output, retries, model fallback and a full audit trail.

Every call is saved to runs/<run_id>/llm_calls/NN_<step>.json with the rendered prompt, the model that
actually answered, token counts, latency and the raw response. That file is the proof that the step ran.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

import requests
from jinja2 import Environment, StrictUndefined

from common import PROMPTS, RunContext, write_json

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Writer and critic are deliberately different models: a model is a weak judge of its own output.
# Run 2 showed: gemini-2.5-* are closed to new keys, and gemini-3.8-flash's free quota runs out after a few
# dozen calls. Writer = 3.6 Flash (fast, ~5 s a call); ranking and critic = 3.8 Flash, the stronger model,
# used for fewer calls; 3.5 Flash-Lite is the last resort for both.
WRITER_MODELS = [m for m in os.getenv("WRITER_MODELS", "gemini-3.6-flash,gemini-3.5-flash-lite").split(",") if m]
RANK_MODELS = [m for m in os.getenv("RANK_MODELS", "gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite").split(",") if m]
# The critic prefers a model the writer does not use, so a model never grades its own text.
CRITIC_MODELS = [m for m in os.getenv("CRITIC_MODELS", "gemini-3.8-flash,gemini-3.1-flash-lite,gemini-3.5-flash-lite").split(",") if m]

_jinja = Environment(undefined=StrictUndefined, trim_blocks=False, lstrip_blocks=False)


def load_prompt(name: str) -> tuple[str, str, str]:
    """Return (system, user_template, sha) from prompts/<name>.md split on '## SYSTEM' / '## USER'."""
    raw = (PROMPTS / name).read_text(encoding="utf-8")
    sha = hashlib.sha256(raw.encode()).hexdigest()[:10]
    m = re.search(r"## SYSTEM\n(.*?)\n## USER\n(.*)", raw, re.S)
    if not m:
        raise ValueError(f"prompt {name} must contain '## SYSTEM' and '## USER'")
    return m.group(1).strip(), m.group(2).strip(), sha


def render(template: str, **ctx) -> str:
    return _jinja.from_string(template).render(**ctx)


def _thinking_config(model: str, role: str) -> dict | None:
    """Run 1 timed out: with default 'thinking', gemini-3.8-flash spent ~2,500 thought tokens and ~2 minutes
    per call. Writing steps need little deliberation; the critic gets more."""
    if model.startswith("gemini-3"):
        return {"thinkingLevel": "medium" if role == "critic" else "low"}
    if model.startswith("gemini-2.5-pro"):
        return {"thinkingBudget": 2048}
    if model.startswith("gemini-2.5"):
        return {"thinkingBudget": 1024 if role == "critic" else 0}
    return None


def _extract_json(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


class LLM:
    def __init__(self, run: RunContext, mock: bool = False):
        self.run = run
        self.mock = mock
        self.key = os.getenv("GEMINI_API_KEY", "")
        if not mock and not self.key:
            raise SystemExit("GEMINI_API_KEY is not set (add it as a GitHub Actions secret).")
        self.calls_dir = run.dir / "llm_calls"
        self.calls_dir.mkdir(exist_ok=True)
        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}
        self._dead_models: set[str] = set()

    # ------------------------------------------------------------------
    def call(self, step: str, prompt_file: str, role: str = "writer", temperature: float = 0.4,
             mock_response=None, **ctx):
        system, user_tpl, sha = load_prompt(prompt_file)
        system = render(system, **ctx)
        user = render(user_tpl, **ctx)
        models = {"writer": WRITER_MODELS, "rank": RANK_MODELS}.get(role, CRITIC_MODELS)
        self.run.llm_call_count += 1
        n = self.run.llm_call_count
        record = {"n": n, "step": step, "prompt_file": prompt_file, "prompt_sha": sha, "role": role,
                  "temperature": temperature, "system": system, "user": user}

        if self.mock:
            record.update(model="mock", latency_s=0, usage={}, raw=json.dumps(mock_response))
            write_json(self.calls_dir / f"{n:02d}_{step}.json", record)
            return mock_response, record

        last_err = None
        for model in models:
            if model in self._dead_models:
                continue
            thinking = _thinking_config(model, role)
            for attempt in range(6):
                t0 = time.time()
                gen = {"temperature": temperature, "responseMimeType": "application/json"}
                if thinking:
                    gen["thinkingConfig"] = thinking
                try:
                    r = requests.post(
                        API.format(model=model),
                        headers={"x-goog-api-key": self.key, "Content-Type": "application/json"},
                        json={
                            "systemInstruction": {"parts": [{"text": system}]},
                            "contents": [{"role": "user", "parts": [{"text": user}]}],
                            "generationConfig": gen,
                        },
                        timeout=180,
                    )
                except requests.RequestException as e:
                    last_err = str(e)
                    time.sleep(5 * (attempt + 1))
                    continue
                latency = round(time.time() - t0, 1)
                if r.status_code == 400 and thinking and "think" in r.text.lower():
                    self.run.log("llm", f"{model} rejected thinkingConfig, retrying without it")
                    thinking = None
                    continue
                low = r.text.lower()
                if r.status_code in (404, 400) and any(s in low for s in ("not found", "not supported", "no longer available")):
                    self.run.log("llm", f"model {model} unavailable, falling back", status=r.status_code)
                    self._dead_models.add(model)
                    last_err = r.text[:300]
                    break
                if r.status_code == 429 and ("perday" in low.replace("_", "").replace(" ", "") or attempt >= 1):
                    # daily quota gone (or still limited after one wait): move to the next model now
                    self.run.log("llm", f"{model} quota exhausted (429), falling back to the next model")
                    self._dead_models.add(model)
                    last_err = r.text[:300]
                    break
                if r.status_code in (429, 500, 502, 503, 504):
                    wait = 30 if r.status_code == 429 else min(40, 8 * (attempt + 1))
                    self.run.log("llm", f"{model} HTTP {r.status_code}, retry in {wait}s")
                    last_err = r.text[:300]
                    time.sleep(wait)
                    continue
                if r.status_code != 200:
                    last_err = f"HTTP {r.status_code}: {r.text[:300]}"
                    break
                body = r.json()
                try:
                    text = "".join(p.get("text", "") for p in body["candidates"][0]["content"]["parts"]
                                   if not p.get("thought"))
                    data = _extract_json(text)
                    if isinstance(data, list) and data and isinstance(data[0], dict):
                        data = data[0]          # Flash-Lite sometimes wraps the object in an array (run 3)
                    if not isinstance(data, dict):
                        raise ValueError("expected a JSON object")
                except Exception as e:  # malformed JSON -> retry once with the same model
                    last_err = f"bad JSON: {e}"
                    continue
                usage = body.get("usageMetadata", {})
                self.usage["calls"] += 1
                self.usage["input_tokens"] += usage.get("promptTokenCount", 0)
                self.usage["output_tokens"] += usage.get("candidatesTokenCount", 0)
                record.update(model=body.get("modelVersion", model), requested_model=model,
                              latency_s=latency, usage=usage, raw=text)
                write_json(self.calls_dir / f"{n:02d}_{step}.json", record)
                self.run.log("llm", f"{step}: {record['model']} ok in {latency}s",
                             in_tok=usage.get("promptTokenCount"), out_tok=usage.get("candidatesTokenCount"))
                time.sleep(float(os.getenv("LLM_PACING_S", "4")))  # stay under free-tier RPM
                return data, record
        record.update(model=None, error=last_err)
        write_json(self.calls_dir / f"{n:02d}_{step}_FAILED.json", record)
        raise RuntimeError(f"LLM step {step} failed on all models: {last_err}")

"""AI provider layer.

Three modes so the app works for anyone, with or without a paid AI plan:
  * "anthropic" - Claude API with the candidate's own API key (pay-as-you-go, cents per job)
  * "ollama"    - a free model running locally on the laptop (https://ollama.com)
  * "none"      - built-in rules only (everything still works, tailoring is keyword-based)
"""
from __future__ import annotations

import json
import re
import time

import httpx

from . import db

CLAUDE_MODELS = [
    ("claude-opus-5-5", "Claude Opus 5.5 - best quality"),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5 - balanced"),
    ("claude-haiku-5-5", "Claude Haiku 5.5 - lowest cost"),
]
# Models that accept the server-side refusal fallback parameter.
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}


# Free local models (Ollama). Sizes are the download size; RAM is what the laptop should have.
OLLAMA_MODELS = [
    ("qwen3:8b", "Qwen3 8B - best quality (5.2 GB download, needs 24 GB+ RAM)"),
    ("llama3.1:8b", "Llama 3.1 8B - solid all-rounder (4.9 GB, 24 GB+ RAM)"),
    ("qwen3:4b", "Qwen3 4B - recommended for 8-16 GB RAM laptops (2.6 GB)"),
    ("gemma3:4b", "Gemma 3 4B - light and fast (3.3 GB, 8 GB RAM)"),
]
def total_ram_gb() -> float:
    try:
        import sys
        if sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 2**30
        import os
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except Exception:
        return 16.0


# The 8B model needs ~6.5 GB on its own. Tested on a "16 GB" laptop (13.7 GiB usable) with a browser open:
# Windows swapped it to disk and one tailored resume took 1.7 hours. So 8B only from 20 GB up (a 24/32 GB laptop).
DEFAULT_OLLAMA_MODEL = "qwen3:8b" if total_ram_gb() >= 20 else "qwen3:4b"


class LLMUnavailable(Exception):
    pass


def config() -> dict:
    cfg = db.get("ai", {}) or {}
    return {
        "provider": cfg.get("provider", "ollama"),
        "model": cfg.get("model", "claude-opus-5-5"),
        "ollama_url": cfg.get("ollama_url", "http://127.0.0.1:11434"),
        "ollama_model": cfg.get("ollama_model", DEFAULT_OLLAMA_MODEL),
        "has_key": bool(db.get_secret("anthropic_api_key")),
    }


_ready_cache = {"t": 0.0, "ok": False}


def enabled() -> bool:
    c = config()
    if c["provider"] == "anthropic":
        return c["has_key"]
    if c["provider"] == "ollama":
        # Quietly fall back to rules until Ollama + the model are installed; re-check every minute.
        if time.time() - _ready_cache["t"] > 60:
            st = ollama_status()
            _ready_cache.update(t=time.time(), ok=bool(st.get("running") and st.get("model_ready")))
        return _ready_cache["ok"]
    return False


def complete(system: str, prompt: str, max_tokens: int = 16000, effort: str = "medium") -> str:
    c = config()
    if c["provider"] == "anthropic":
        return _claude(system, prompt, c["model"], max_tokens, effort)
    if c["provider"] == "ollama":
        return _ollama(system, prompt, c)
    raise LLMUnavailable("AI is turned off (Settings > AI). Using built-in rules instead.")


def _claude(system: str, prompt: str, model: str, max_tokens: int, effort: str) -> str:
    import anthropic

    key = db.get_secret("anthropic_api_key")
    if not key:
        raise LLMUnavailable("No Claude API key saved in Settings.")
    client = anthropic.Anthropic(api_key=key, timeout=600)
    kwargs = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        output_config={"effort": effort},
        messages=[{"role": "user", "content": prompt}],
    )
    try:
        if model in _FALLBACK_MODELS:
            with client.beta.messages.stream(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            ) as stream:
                msg = stream.get_final_message()
        else:
            with client.messages.stream(**kwargs) as stream:
                msg = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise LLMUnavailable("Claude rejected the API key. Check it in Settings > AI.")
    except anthropic.PermissionDeniedError:
        raise LLMUnavailable("This API key cannot use that model. Pick another model in Settings > AI.")
    except anthropic.NotFoundError:
        raise LLMUnavailable(f"Model {model} not found. Pick another model in Settings > AI.")
    except anthropic.RateLimitError:
        raise LLMUnavailable("Claude rate limit reached. Try again in a minute.")
    except anthropic.APIStatusError as e:
        raise LLMUnavailable(f"Claude API error ({e.status_code}): {e.message}")
    except anthropic.APIConnectionError:
        raise LLMUnavailable("Could not reach the Claude API. Check the internet connection.")
    if msg.stop_reason == "refusal":
        raise LLMUnavailable("Claude declined this request.")
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _ollama(system: str, prompt: str, c: dict, json_mode: bool = False) -> str:
    body = {
        "model": c["ollama_model"],
        "stream": False,
        "think": False,  # Qwen3-style models: skip the slow reasoning trace
        "keep_alive": "30m",
        # num_predict caps the reply: small models in JSON mode can otherwise pad with whitespace for minutes
        "options": {"num_ctx": 8192, "temperature": 0.3, "num_predict": 3000 if json_mode else 1200},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    if json_mode:
        body["format"] = "json"
    url = f"{c['ollama_url'].rstrip('/')}/api/chat"
    try:
        r = httpx.post(url, json=body, timeout=900)
        if r.status_code == 400 and "think" in r.text:  # older Ollama without the think option
            body.pop("think")
            r = httpx.post(url, json=body, timeout=900)
        if r.status_code == 404:
            raise LLMUnavailable(f"The model '{c['ollama_model']}' is not downloaded yet. Settings > AI > Download model.")
        r.raise_for_status()
        d = r.json()
        text = d["message"]["content"]
        db.log(f"Local AI: {d.get('prompt_eval_count', 0)} tokens in, {d.get('eval_count', 0)} out, "
               f"{(d.get('total_duration') or 0) / 1e9:.0f}s", "debug")
    except httpx.ConnectError:
        raise LLMUnavailable("Ollama is not running. Install it from ollama.com (it starts automatically), then try again.")
    except httpx.HTTPError as e:
        raise LLMUnavailable(f"Ollama error: {e}")
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    if "</think>" in text:  # some models open the reasoning inside their template, so only the end tag shows
        text = text.rsplit("</think>", 1)[1]
    return text.strip()


def ollama_status() -> dict:
    c = config()
    try:
        r = httpx.get(f"{c['ollama_url'].rstrip('/')}/api/tags", timeout=4)
        models = [m["name"] for m in r.json().get("models", [])]
        v = httpx.get(f"{c['ollama_url'].rstrip('/')}/api/version", timeout=4).json().get("version", "")
    except Exception:
        return {"running": False, "models": [], "version": ""}
    want = c["ollama_model"]
    has = any(m == want or m.split(":")[0] == want or m == want + ":latest" for m in models)
    return {"running": True, "version": v, "models": models, "model": want, "model_ready": has}


pull_state = {"running": False, "model": "", "status": "", "completed": 0, "total": 0, "error": ""}


def ollama_pull(model: str) -> None:
    """Download a model through the local Ollama service (runs in a background thread)."""
    c = config()
    pull_state.update(running=True, model=model, status="starting", completed=0, total=0, error="")
    try:
        with httpx.stream("POST", f"{c['ollama_url'].rstrip('/')}/api/pull", json={"model": model, "stream": True}, timeout=None) as r:
            for line in r.iter_lines():
                if not line:
                    continue
                d = json.loads(line)
                if d.get("error"):
                    pull_state["error"] = d["error"]
                    break
                pull_state["status"] = d.get("status", "")
                if d.get("total"):
                    pull_state["total"], pull_state["completed"] = d["total"], d.get("completed", 0)
    except Exception as e:  # noqa: BLE001
        pull_state["error"] = f"Download failed: {e}"
    finally:
        pull_state["running"] = False
        _ready_cache["t"] = 0


def complete_json(system: str, prompt: str, **kw):
    """Ask for JSON and parse it leniently (works for Claude and small local models)."""
    system = system + "\n\nReply with ONLY valid JSON. No markdown fences, no commentary."
    c = config()
    if c["provider"] == "ollama":
        return parse_json(_ollama(system, prompt, c, json_mode=True))
    return parse_json(complete(system, prompt, **kw))


def parse_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        s, e = text.find(open_c), text.rfind(close_c)
        if s != -1 and e > s:
            try:
                return json.loads(text[s : e + 1])
            except json.JSONDecodeError:
                continue
    raise LLMUnavailable("The AI reply was not valid JSON. Try again or switch model.")


def ensure_local_model(wait_seconds: int = 90) -> None:
    """On startup: once Ollama is up, download the chosen model if it isn't there yet (first run only)."""
    if config()["provider"] != "ollama":
        return
    for _ in range(wait_seconds // 5):
        st = ollama_status()
        if st["running"]:
            if not st["model_ready"] and not pull_state["running"]:
                db.log(f"Downloading the free local AI model {st['model']} (one time, a few GB). JobPilot keeps working meanwhile.")
                ollama_pull(st["model"])
                if not pull_state["error"]:
                    db.log(f"Local AI model {st['model']} is ready.")
            return
        time.sleep(5)

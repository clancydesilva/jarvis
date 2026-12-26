"""Streaming Gemini REST API client using Python stdlib only."""

from __future__ import annotations

import json
import os
import threading
from typing import Any, Callable
import urllib.error
import urllib.request

PLACEHOLDER_KEY = "YOUR_GEMINI_API_KEY_HERE"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
EXCLUDED_MODEL_KEYWORDS = (
    "embedding",
    "imagen",
    "veo",
    "aqa",
    "tts",
    "live",
    "audio",
    "robotics",
    "computer-use",
    "image",
    "transcribe",
    "customtools",
)


def resolve_api_key(api_cfg: dict[str, Any]) -> str:
    """Resolve Gemini API key from config.json, falling back to GEMINI_API_KEY env var."""
    cfg_key = str(api_cfg.get("gemini_api_key", "")).strip()
    if cfg_key and cfg_key != PLACEHOLDER_KEY:
        return cfg_key
    return os.environ.get("GEMINI_API_KEY", "").strip()


def _model_sort_key(name: str) -> tuple[int, str]:
    n = name.lower()
    if n == "gemini-3.5-flash-lite":
        return (0, n)
    if n == "gemini-3.5-flash":
        return (1, n)
    if n == "gemini-4-helium":
        return (2, n)
    if n == "gemini-helium":
        return (3, n)
    if n.startswith("gemini-4"):
        return (4, n)
    if n.startswith("gemini-3"):
        return (5, n)
    return (6, n)


def filter_chat_models(raw_models: list[dict[str, Any]]) -> list[str]:
    """Filter raw /v1beta/models entries down to deduplicated Gemini chat models."""
    seen: set[str] = set()
    kept: list[str] = []
    for entry in raw_models:
        if not isinstance(entry, dict):
            continue
        methods = entry.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        raw_name = str(entry.get("name", "")).strip()
        if raw_name.startswith("models/"):
            raw_name = raw_name[7:]
        low = raw_name.lower()
        if not low.startswith("gemini-"):
            continue
        if any(kw in low for kw in EXCLUDED_MODEL_KEYWORDS):
            continue
        if raw_name not in seen:
            seen.add(raw_name)
            kept.append(raw_name)
    kept.sort(key=_model_sort_key)
    return kept


def list_models(api_key: str, timeout: int = 10) -> list[str]:
    """Fetch available Gemini chat model IDs supported by api_key."""
    if not api_key:
        return []
    req = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/models",
        headers={"x-goog-api-key": api_key, "Accept": "application/json"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    raw = body.get("models")
    if not isinstance(raw, list):
        return []
    return filter_chat_models(raw)


def parse_sse_chunk(line: str) -> str:
    """Parse a single SSE line from Gemini streamGenerateContent?alt=sse."""
    s = line.strip()
    if not s or not s.startswith("data:"):
        return ""
    data_str = s[5:].strip()
    if not data_str or data_str == "[DONE]":
        return ""
    try:
        payload = json.loads(data_str)
    except json.JSONDecodeError:
        return ""
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return ""
    content = candidates[0].get("content") or {}
    parts = content.get("parts") or []
    return "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))


def _extract_http_error(exc: urllib.error.HTTPError) -> str:
    raw = ""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
    except Exception:
        pass
    try:
        data = json.loads(raw)
        msg = data.get("error", {}).get("message")
        if msg:
            return f"Gemini API error ({exc.code}): {msg}"
    except Exception:
        pass
    snippet = raw.strip()[:260]
    return f"HTTP {exc.code}: {snippet}" if snippet else f"HTTP {exc.code}"


def stream_chat(
    *,
    api_key: str,
    model: str,
    system_prompt: str,
    contents: list[dict[str, Any]],
    on_chunk: Callable[[str], None],
    on_done: Callable[[str, bool], None],
    on_error: Callable[[str], None],
    cancel_event: threading.Event | None = None,
    timeout: int = 180,
) -> None:
    """Stream a Gemini response over SSE and invoke callbacks."""
    if not api_key:
        on_error("No Gemini API key configured. Click the gear icon (⚙) to add your key.")
        return

    clean_model = str(model or DEFAULT_MODEL).strip()
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{clean_model}:streamGenerateContent?alt=sse"
    )

    payload: dict[str, Any] = {"contents": contents}
    if system_prompt and system_prompt.strip():
        payload["systemInstruction"] = {"parts": [{"text": system_prompt.strip()}]}

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    chunks: list[str] = []
    cancelled = False
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw_line in resp:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                line = raw_line.decode("utf-8", errors="replace")
                delta = parse_sse_chunk(line)
                if delta:
                    chunks.append(delta)
                    on_chunk(delta)
    except urllib.error.HTTPError as exc:
        on_error(_extract_http_error(exc))
        return
    except urllib.error.URLError as exc:
        on_error(f"Network error: {exc.reason}")
        return
    except Exception as exc:
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
        else:
            on_error(str(exc))
            return

    on_done("".join(chunks), cancelled)

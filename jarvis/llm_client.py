"""Multi-provider BYOK streaming LLM client (Gemini, Anthropic Claude, OpenAI-compatible)."""

from __future__ import annotations

import json
import os
import threading
from typing import Any, Callable
import urllib.error
import urllib.request

from jarvis.gemini_client import stream_chat as stream_gemini_chat

PROVIDER_ENV_VARS: dict[str, str] = {
    "gemini": "GEMINI_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "ollama": "",
}

PLACEHOLDER_PREFIX = "YOUR_"
PLACEHOLDER_SUFFIX = "_HERE"


def is_placeholder_key(value: str) -> bool:
    s = str(value or "").strip()
    return not s or (s.startswith(PLACEHOLDER_PREFIX) and s.endswith(PLACEHOLDER_SUFFIX))


def resolve_provider_key(
    provider_id: str,
    provider_cfg: dict[str, Any],
    legacy_api_cfg: dict[str, Any] | None = None,
) -> str:
    """Resolve API key for provider_id, ignoring placeholders and checking env vars."""
    pid = str(provider_id or "gemini").strip().lower()
    raw_key = str(provider_cfg.get("api_key", "")).strip()
    if not is_placeholder_key(raw_key):
        return raw_key

    if pid == "gemini" and legacy_api_cfg:
        legacy_key = str(legacy_api_cfg.get("gemini_api_key", "")).strip()
        if not is_placeholder_key(legacy_key):
            return legacy_key

    if provider_cfg.get("type") == "openai_compatible" and pid == "ollama":
        return raw_key or "ollama"

    env_name = PROVIDER_ENV_VARS.get(pid, "")
    if env_name:
        return os.environ.get(env_name, "").strip()
    return ""


def parse_openai_sse_chunk(line: str) -> str:
    """Parse a single SSE line from an OpenAI-compatible /chat/completions stream."""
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
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    delta = choices[0].get("delta") or {}
    content = delta.get("content")
    return content if isinstance(content, str) else ""


def parse_anthropic_sse_chunk(line: str) -> str:
    """Parse a single SSE line from an Anthropic /messages stream."""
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
    if payload.get("type") == "content_block_delta":
        delta = payload.get("delta") or {}
        if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
            return delta["text"]
        if isinstance(delta.get("text"), str):
            return delta["text"]
    return ""


def _extract_http_error(exc: urllib.error.HTTPError, provider_label: str) -> str:
    raw = ""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
    except Exception:
        pass
    try:
        data = json.loads(raw)
        err = data.get("error")
        if isinstance(err, dict) and err.get("message"):
            return f"{provider_label} error ({exc.code}): {err['message']}"
        if isinstance(err, str) and err:
            return f"{provider_label} error ({exc.code}): {err}"
    except Exception:
        pass
    snippet = raw.strip()[:260]
    return f"{provider_label} HTTP {exc.code}: {snippet}" if snippet else f"{provider_label} HTTP {exc.code}"


def _to_openai_messages(system_prompt: str, messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if system_prompt and system_prompt.strip():
        out.append({"role": "system", "content": system_prompt.strip()})
    for m in messages:
        role = "assistant" if m.get("role") in ("model", "assistant") else "user"
        text = str(m.get("text", ""))
        if text:
            out.append({"role": role, "content": text})
    return out


def _to_anthropic_messages(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for m in messages:
        role = "assistant" if m.get("role") in ("model", "assistant") else "user"
        text = str(m.get("text", ""))
        if text:
            out.append({"role": role, "content": text})
    return out


def _to_gemini_contents(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        role = "model" if m.get("role") in ("model", "assistant") else "user"
        text = str(m.get("text", ""))
        if text:
            out.append({"role": role, "parts": [{"text": text}]})
    return out


def _stream_sse_request(
    *,
    req: urllib.request.Request,
    parser: Callable[[str], str],
    provider_label: str,
    on_chunk: Callable[[str], None],
    on_done: Callable[[str, bool], None],
    on_error: Callable[[str], None],
    cancel_event: threading.Event | None = None,
    timeout: int = 180,
) -> None:
    chunks: list[str] = []
    cancelled = False
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw_line in resp:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                line = raw_line.decode("utf-8", errors="replace")
                delta = parser(line)
                if delta:
                    chunks.append(delta)
                    on_chunk(delta)
    except urllib.error.HTTPError as exc:
        on_error(_extract_http_error(exc, provider_label))
        return
    except urllib.error.URLError as exc:
        on_error(f"{provider_label} network error: {exc.reason}")
        return
    except Exception as exc:
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
        else:
            on_error(str(exc))
            return

    on_done("".join(chunks), cancelled)


def stream_provider_chat(
    *,
    provider_id: str,
    provider_cfg: dict[str, Any],
    legacy_api_cfg: dict[str, Any] | None,
    model: str,
    system_prompt: str,
    messages: list[dict[str, Any]],
    on_chunk: Callable[[str], None],
    on_done: Callable[[str, bool], None],
    on_error: Callable[[str], None],
    cancel_event: threading.Event | None = None,
    timeout: int = 180,
) -> None:
    """Stream a chat completion from Gemini, Anthropic Claude, or any OpenAI-compatible API."""
    pid = str(provider_id or "gemini").strip().lower()
    ptype = str(provider_cfg.get("type", "gemini")).strip().lower()
    api_key = resolve_provider_key(pid, provider_cfg, legacy_api_cfg)
    active_model = str(model or provider_cfg.get("model", "")).strip()

    if ptype == "gemini":
        stream_gemini_chat(
            api_key=api_key,
            model=active_model or "gemini-3.5-flash-lite",
            system_prompt=system_prompt,
            contents=_to_gemini_contents(messages),
            on_chunk=on_chunk,
            on_done=on_done,
            on_error=on_error,
            cancel_event=cancel_event,
            timeout=timeout,
        )
        return

    if not api_key and pid != "ollama":
        on_error(f"No API key configured for '{pid}'. Open Settings (⚙) to add your key.")
        return

    base_url = str(provider_cfg.get("base_url", "")).strip().rstrip("/")
    if not base_url:
        on_error(f"No base_url configured for provider '{pid}'.")
        return

    if ptype == "anthropic":
        url = f"{base_url}/messages"
        payload: dict[str, Any] = {
            "model": active_model,
            "max_tokens": 4096,
            "stream": True,
            "messages": _to_anthropic_messages(messages),
        }
        if system_prompt and system_prompt.strip():
            payload["system"] = system_prompt.strip()
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            },
            method="POST",
        )
        _stream_sse_request(
            req=req,
            parser=parse_anthropic_sse_chunk,
            provider_label="Claude API",
            on_chunk=on_chunk,
            on_done=on_done,
            on_error=on_error,
            cancel_event=cancel_event,
            timeout=timeout,
        )
        return

    # OpenAI-compatible (DeepSeek, OpenAI, OpenRouter, Ollama, custom gateways)
    url = f"{base_url}/chat/completions"
    payload = {
        "model": active_model,
        "stream": True,
        "messages": _to_openai_messages(system_prompt, messages),
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if pid == "openrouter":
        headers["X-Title"] = "Jarvis Desktop Assistant"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    _stream_sse_request(
        req=req,
        parser=parse_openai_sse_chunk,
        provider_label=f"{pid.capitalize()} API",
        on_chunk=on_chunk,
        on_done=on_done,
        on_error=on_error,
        cancel_event=cancel_event,
        timeout=timeout,
    )

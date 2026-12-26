"""Antigravity Python SDK backend for PC/file control with inline approvals."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any, Callable
import uuid

from jarvis.config import resolve_path
from jarvis.llm_client import resolve_provider_key

log = logging.getLogger("jarvis.agent")

WRITE_OR_EXEC_TOOLS: tuple[str, ...] = (
    "create_file",
    "edit_file",
    "run_command",
)

READ_ONLY_TOOLS: tuple[str, ...] = (
    "list_directory",
    "search_directory",
    "find_file",
    "view_file",
    "search_web",
    "read_url_content",
)


class _NoWindowSubprocessProxy:
    """Proxy for local_connection.subprocess that hides console windows on Windows."""

    def __init__(self, real_subprocess: Any) -> None:
        self._subprocess = real_subprocess

    def __getattr__(self, name: str) -> Any:
        return getattr(self._subprocess, name)

    def Popen(self, *args: Any, **kwargs: Any) -> Any:
        if sys.platform == "win32":
            no_window = getattr(self._subprocess, "CREATE_NO_WINDOW", 0x08000000)
            kwargs["creationflags"] = int(kwargs.get("creationflags", 0)) | no_window
            if kwargs.get("startupinfo") is None:
                si = self._subprocess.STARTUPINFO()
                si.dwFlags |= self._subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = self._subprocess.SW_HIDE
                kwargs["startupinfo"] = si
        return self._subprocess.Popen(*args, **kwargs)


def patch_antigravity_no_window(target_module: Any | None = None) -> bool:
    """Idempotently wrap local_connection.subprocess.Popen to avoid console pop-ups on Windows."""
    if sys.platform != "win32" and target_module is None:
        return False
    if target_module is None:
        from google.antigravity.connections.local import local_connection as target_module  # type: ignore

    if getattr(target_module, "_jarvis_no_window_patched", False):
        return True
    target_module.subprocess = _NoWindowSubprocessProxy(target_module.subprocess)
    setattr(target_module, "_jarvis_no_window_patched", True)
    return True


def _format_agent_error(exc: Exception) -> str:
    """Log the full agent exception and return a clean, bounded error message for the UI."""
    log.error("Antigravity agent error: %s", exc)
    msg = str(exc).strip()
    if "Harness stderr:" in msg and len(msg) > 450:
        lead = msg.split("Harness stderr:", 1)[0].strip()
        if "WS close code 1006" in lead or "exited unexpectedly" in lead:
            msg = f"{lead} (session was reset; try again)"
        else:
            msg = f"{lead} (session was reset; see logs for details)"
    if len(msg) > 500:
        msg = msg[:497] + "..."
    return msg


def normalize_permission_mode(permission_mode: str | None) -> str:
    """Normalize Agent autonomy level (migrating legacy 'read_only' to 'ask')."""
    raw = str(permission_mode or "ask").strip().lower()
    if raw == "read_only":
        return "ask"
    if raw in ("ask_all", "ask", "allow_all"):
        return raw
    return "ask"


def format_prior_context_prompt(prior_messages: list[dict[str, Any]], prompt: str) -> str:
    """Seed a brand-new Agent session with recent messages from the chat transcript."""
    if not prior_messages:
        return prompt
    lines: list[str] = []
    for msg in prior_messages[-10:]:
        text = str(msg.get("text") or "").strip()
        if not text:
            continue
        if len(text) > 800:
            text = text[:797] + "..."
        label = "Assistant" if msg.get("role") in ("model", "assistant") else "User"
        lines.append(f"{label}: {text}")
    if not lines:
        return prompt
    history_block = "\n".join(lines)
    return (
        "[Previous conversation history]\n"
        f"{history_block}\n\n"
        "[Current user message]\n"
        f"{prompt}"
    )


def parse_deny_pattern(pattern: str) -> str:
    """Return a clean policy pattern string for google.antigravity.policy.deny."""
    return str(pattern or "").strip()


def build_agent_policies(
    permission_mode: str,
    deny_patterns: list[str] | None,
    approval_handler: Callable[..., Any] | None = None,
) -> list[Any]:
    """Build google.antigravity.policy rules for the configured autonomy level."""
    from google.antigravity import policy  # type: ignore

    mode = normalize_permission_mode(permission_mode)
    rules: list[Any] = []

    if mode == "ask_all":
        rules.append(policy.ask_user("*", handler=approval_handler))
    elif mode == "allow_all":
        rules.append(policy.allow_all())
    else:
        # "ask": allow read-only tools automatically, prompt user for edits/commands
        for tool_name in READ_ONLY_TOOLS:
            rules.append(policy.allow(tool_name))
        for tool_name in WRITE_OR_EXEC_TOOLS:
            rules.append(policy.ask_user(tool_name, handler=approval_handler))

    # Deny rules always take precedence (Deny > Ask > Allow)
    for raw in deny_patterns or []:
        pat = parse_deny_pattern(raw)
        if pat:
            rules.append(policy.deny(pat, reason=f"Blocked by deny rule: {pat}"))

    return rules


def format_tool_summary(name: str, args: Any) -> str:
    """Format a compact one-line summary for a tool-call pill in the UI."""
    if not isinstance(args, dict) or not args:
        return name
    for key in ("CommandLine", "command", "Path", "path", "TargetFile", "Query", "query", "url", "Url"):
        val = args.get(key)
        if val:
            s = str(val).replace("\n", " ").strip()
            if len(s) > 72:
                s = s[:69] + "..."
            return f"{name}: {s}"
    first_k = next(iter(args))
    first_v = str(args[first_k]).replace("\n", " ").strip()
    if len(first_v) > 64:
        first_v = first_v[:61] + "..."
    return f"{name}: {first_v}"


class AntigravityBackend:
    """Runs a persistent google-antigravity Agent on a dedicated asyncio event loop thread."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

        self._agent: Any = None
        self._agent_cm: Any = None
        self._agent_key: tuple[Any, ...] | None = None
        self._current_response: Any = None

        self._pending_lock = threading.Lock()
        self._pending_approvals: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Future[bool]]] = {}
        self._approval_cb: Callable[[str, str, str, str], None] | None = None
        self._tool_cb: Callable[[str, str, str], None] | None = None

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is not None and self._thread is not None and self._thread.is_alive():
            return self._loop
        self._ready.clear()

        def _runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._ready.set()
            loop.run_forever()
            loop.close()

        self._thread = threading.Thread(target=_runner, name="JarvisAntigravityLoop", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        assert self._loop is not None
        return self._loop

    def resolve_approval(self, req_id: str, approved: bool) -> bool:
        """Resolve a pending inline Allow/Deny permission prompt from the UI."""
        with self._pending_lock:
            entry = self._pending_approvals.pop(str(req_id), None)
        if entry is None:
            return False
        loop, fut = entry
        if not fut.done():
            loop.call_soon_threadsafe(fut.set_result, bool(approved))
        return True

    def cancel_all_approvals(self) -> None:
        with self._pending_lock:
            pending = list(self._pending_approvals.values())
            self._pending_approvals.clear()
        for loop, fut in pending:
            if not fut.done():
                loop.call_soon_threadsafe(fut.set_result, False)

    def stop(self) -> None:
        """Cancel the active streaming response and deny any waiting approval."""
        self.cancel_all_approvals()
        resp = self._current_response
        loop = self._loop
        if resp is not None and loop is not None and loop.is_running():
            async def _cancel() -> None:
                try:
                    c = resp.cancel()
                    if asyncio.iscoroutine(c):
                        await c
                except Exception:
                    pass
            asyncio.run_coroutine_threadsafe(_cancel(), loop)

    def reset(self) -> None:
        """Tear down the active agent session so the next message starts fresh."""
        self.stop()
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        asyncio.run_coroutine_threadsafe(self._close_agent(), loop)

    def shutdown(self) -> None:
        self.cancel_all_approvals()
        loop = self._loop
        if loop is not None and loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(self._close_agent(), loop)
            try:
                fut.result(timeout=3.0)
            except Exception:
                pass
            loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._loop = None

    async def _close_agent(self) -> None:
        cm = self._agent_cm
        self._agent = None
        self._agent_cm = None
        self._agent_key = None
        if cm is not None:
            try:
                await cm.__aexit__(None, None, None)
            except Exception:
                log.exception("Error closing Antigravity agent")

    def _build_config(
        self,
        *,
        provider_id: str,
        provider_cfg: dict[str, Any],
        legacy_api_cfg: dict[str, Any] | None,
        model: str,
        system_prompt: str,
        agent_cfg: dict[str, Any],
        conversation_id: str | None = None,
    ) -> tuple[Any, tuple[Any, ...]]:
        from google.antigravity import (  # type: ignore
            CapabilitiesConfig,
            LocalAgentConfig,
            LocalOpenAIAgentConfig,
            types,
        )

        pid = str(provider_id or "gemini").strip().lower()
        ptype = str(provider_cfg.get("type", "gemini")).strip().lower()
        api_key = resolve_provider_key(pid, provider_cfg, legacy_api_cfg)
        permission_mode = normalize_permission_mode(agent_cfg.get("permission_mode", "ask"))
        deny_patterns = list(agent_cfg.get("deny_patterns") or [])
        conv_id = str(conversation_id or "").strip() or None

        raw_ws = str(agent_cfg.get("workspace_dir", "")).strip()
        ws_path = Path(raw_ws).expanduser() if raw_ws else Path.home()
        if not ws_path.exists():
            ws_path = Path.home()
        workspaces = [str(ws_path.resolve())]

        save_dir = str(resolve_path("data/antigravity_sessions"))
        Path(save_dir).mkdir(parents=True, exist_ok=True)
        app_data_dir = str(resolve_path("data/antigravity_appdata").resolve())
        Path(app_data_dir).mkdir(parents=True, exist_ok=True)

        async def _ask_handler(tool_call: Any, reason: str = "") -> bool:
            cb = self._approval_cb
            if cb is None:
                return False
            loop = asyncio.get_running_loop()
            req_id = uuid.uuid4().hex[:10]
            fut: asyncio.Future[bool] = loop.create_future()
            with self._pending_lock:
                self._pending_approvals[req_id] = (loop, fut)
            t_name = str(getattr(tool_call, "name", "tool"))
            t_args = getattr(tool_call, "args", {})
            summary = format_tool_summary(t_name, t_args)
            cb(req_id, t_name, summary, str(reason or ""))
            try:
                return bool(await asyncio.wait_for(fut, timeout=300.0))
            except asyncio.TimeoutError:
                with self._pending_lock:
                    self._pending_approvals.pop(req_id, None)
                return False

        policies = build_agent_policies(permission_mode, deny_patterns, approval_handler=_ask_handler)
        capabilities = CapabilitiesConfig(enable_subagents=True)

        session_kwargs: dict[str, Any] = {}
        if conv_id and len(conv_id) >= 32:
            session_kwargs["conversation_id"] = conv_id
            session_kwargs["session_continuation_mode"] = types.SessionContinuationMode.CREATE_OR_RESUME

        config_key = (
            pid,
            ptype,
            model,
            str(provider_cfg.get("base_url", "")),
            api_key[:6],
            workspaces[0],
            permission_mode,
            tuple(deny_patterns),
            conv_id or "",
        )

        if ptype == "gemini":
            if not api_key:
                raise ValueError("No Gemini API key configured. Open Settings (⚙) to add your key.")
            cfg = LocalAgentConfig(
                api_key=api_key,
                model=model or "gemini-3.5-flash-lite",
                system_instructions=system_prompt or "You are Jarvis, a concise Windows desktop agent.",
                capabilities=capabilities,
                policies=policies,
                workspaces=workspaces,
                save_dir=save_dir,
                app_data_dir=app_data_dir,
                **session_kwargs,
            )
            return cfg, config_key

        if ptype == "anthropic":
            raise ValueError(
                "Antigravity Agent mode supports Gemini or OpenAI-compatible endpoints (e.g. Ollama, LM Studio, or OpenRouter). "
                "Turn Agent mode off to use native Anthropic Claude directly."
            )

        # OpenAI-compatible (Ollama, LM Studio, or gateways)
        base_url = str(provider_cfg.get("base_url", "")).strip()
        if not base_url:
            raise ValueError(f"No base_url configured for provider '{pid}'.")
        env = {"OPENAI_API_KEY": api_key} if api_key else None
        cfg = LocalOpenAIAgentConfig(
            base_url=base_url,
            model=model,
            system_instructions=system_prompt or "You are Jarvis, a concise Windows desktop agent.",
            capabilities=capabilities,
            policies=policies,
            workspaces=workspaces,
            save_dir=save_dir,
            app_data_dir=app_data_dir,
            env=env,
            **session_kwargs,
        )
        return cfg, config_key

    def run_chat(
        self,
        *,
        provider_id: str,
        provider_cfg: dict[str, Any],
        legacy_api_cfg: dict[str, Any] | None,
        model: str,
        system_prompt: str,
        agent_cfg: dict[str, Any],
        prompt: str,
        on_chunk: Callable[[str], None],
        on_thought: Callable[[str], None],
        on_tool_call: Callable[[str, str, str], None],
        on_approval: Callable[[str, str, str, str], None],
        on_done: Callable[[str, bool], None],
        on_error: Callable[[str], None],
        conversation_id: str | None = None,
    ) -> None:
        """Schedule an agent turn on the dedicated asyncio loop."""
        self._approval_cb = on_approval
        self._tool_cb = on_tool_call
        loop = self._ensure_loop()

        async def _task() -> None:
            chunks: list[str] = []
            cancelled = False
            try:
                cfg, cfg_key = self._build_config(
                    provider_id=provider_id,
                    provider_cfg=provider_cfg,
                    legacy_api_cfg=legacy_api_cfg,
                    model=model,
                    system_prompt=system_prompt,
                    agent_cfg=agent_cfg,
                    conversation_id=conversation_id,
                )
                if self._agent is None or self._agent_key != cfg_key:
                    await self._close_agent()
                    patch_antigravity_no_window()
                    from google.antigravity import Agent  # type: ignore

                    self._agent_cm = Agent(cfg)
                    self._agent = await self._agent_cm.__aenter__()
                    self._agent_key = cfg_key

                response = await self._agent.chat(prompt)
                self._current_response = response

                async def _pump_thoughts() -> None:
                    try:
                        async for th in response.thoughts:
                            if th:
                                on_thought(str(th))
                    except Exception:
                        pass

                async def _pump_tools() -> None:
                    try:
                        async for tc in response.tool_calls:
                            t_id = str(getattr(tc, "id", uuid.uuid4().hex[:8]))
                            t_name = str(getattr(tc, "name", "tool"))
                            t_args = getattr(tc, "args", {})
                            summary = format_tool_summary(t_name, t_args)
                            on_tool_call(t_id, t_name, summary)
                    except Exception:
                        pass

                thought_task = asyncio.create_task(_pump_thoughts())
                tool_task = asyncio.create_task(_pump_tools())

                async for token in response:
                    tok = str(token)
                    if tok:
                        chunks.append(tok)
                        on_chunk(tok)

                await asyncio.gather(thought_task, tool_task, return_exceptions=True)
            except asyncio.CancelledError:
                cancelled = True
            except Exception as exc:
                await self._close_agent()
                on_error(_format_agent_error(exc))
                return
            finally:
                self._current_response = None

            on_done("".join(chunks), cancelled)

        asyncio.run_coroutine_threadsafe(_task(), loop)

"""Floating two-state Copilot Quick-View WebView2 popup window."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
from typing import Any, Callable
import uuid
import webbrowser

from jarvis.chat_store import ChatStore
from jarvis.config import DEFAULT_CONFIG_PATH, load_config, resolve_path, save_config
from jarvis.gemini_client import DEFAULT_MODEL, list_models, resolve_api_key, stream_chat
from jarvis.win32_utils import (
    apply_window_styles,
    begin_window_drag,
    compute_popup_rect,
    force_foreground,
    get_system_dpi_scale,
    get_window_rect,
    get_work_area,
    is_window_topmost,
    position_window,
    set_textbox_placeholder,
)

log = logging.getLogger("jarvis.popup")

AUTH_HOST_SUBSTRINGS = (
    "accounts.google.com",
    "myaccount.google.com",
    "gds.google.com",
)

BG_DARK = (24, 25, 28)        # #18191C
BG_HOVER = (46, 48, 54)       # #2E3036
BG_ACTIVE = (60, 63, 70)      # #3C3F46
BORDER_SUBTLE = (46, 48, 54)  # #2E3036
TEXT_PRIMARY = (236, 238, 242)
TEXT_MUTED = (168, 174, 184)
ACCENT_BLUE = (59, 130, 246)       # #3B82F6
ACCENT_BLUE_HOVER = (96, 165, 250) # #60A5FA
CLOSE_RED = (196, 43, 28)
PIN_ACTIVE_BG = (37, 68, 118)
PIN_ACTIVE_FG = (219, 234, 254)

FOCUS_GEMINI_JS = """
(() => {
  try {
    const selectors = [
      'rich-textarea [contenteditable="true"]',
      'div[contenteditable="true"][role="textbox"]',
      '.ql-editor[contenteditable="true"]',
      'textarea'
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && el.offsetParent !== null) {
        el.focus();
        return true;
      }
    }
    return false;
  } catch (e) {
    return false;
  }
})();
"""

MINIMAL_CSS_JS = """
(() => {
  try {
    const id = 'jarvis-minimal-style';
    if (document.getElementById(id)) return;
    const style = document.createElement('style');
    style.id = id;
    style.textContent = `
      ::-webkit-scrollbar { width: 6px; height: 6px; }
      ::-webkit-scrollbar-track { background: transparent; }
      ::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.18); border-radius: 999px; }
      ::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.3); }
    `;
    (document.head || document.documentElement).appendChild(style);
  } catch (e) {}
})();
"""

TOGGLE_HISTORY_JS = """
(() => {
  try {
    const selectors = [
      'button[data-test-id="side-nav-menu-button"]',
      'button[aria-label*="Main menu" i]',
      'button[aria-label*="Close sidebar" i]',
      'button[aria-label*="Open sidebar" i]',
      'button[aria-label*="menu" i]'
    ];
    for (const sel of selectors) {
      const btn = document.querySelector(sel);
      if (btn && btn.offsetParent !== null) {
        btn.click();
        return true;
      }
    }
    return false;
  } catch (e) {
    return false;
  }
})();
"""

COLLAPSE_SIDEBAR_JS = """
(() => {
  try {
    const btn = document.querySelector(
      'button[data-test-id="side-nav-menu-button"], button[aria-label*="Main menu" i], button[aria-label*="Close sidebar" i]'
    );
    const nav = document.querySelector('bard-sidenav, side-navigation-content');
    if (btn && nav && nav.getBoundingClientRect().width > 120) {
      btn.click();
    }
  } catch (e) {}
})();
"""


def _build_submit_gemini_js(query: str) -> str:
    """Build a Trusted-Types-safe JS snippet that fills Gemini's composer and submits."""
    q_json = json.dumps(query)
    return f"""
(() => {{
  const query = {q_json};
  const findComposer = () => {{
    const selectors = [
      'rich-textarea [contenteditable="true"]',
      'div[contenteditable="true"][role="textbox"]',
      '.ql-editor[contenteditable="true"]',
      'textarea'
    ];
    for (const sel of selectors) {{
      const el = document.querySelector(sel);
      if (el && el.offsetParent !== null) return el;
    }}
    return null;
  }};

  const findSendBtn = () => {{
    const selectors = [
      'button.send-button:not([disabled]):not([aria-disabled="true"])',
      'button[aria-label*="Send message" i]:not([disabled]):not([aria-disabled="true"])',
      'button[aria-label*="Send" i]:not([disabled]):not([aria-disabled="true"])',
      'button[aria-label*="Submit" i]:not([disabled]):not([aria-disabled="true"])'
    ];
    for (const sel of selectors) {{
      const btn = document.querySelector(sel);
      if (btn && btn.offsetParent !== null) return btn;
    }}
    return null;
  }};

  const submitInto = (el) => {{
    try {{
      el.focus();
      if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {{
        el.value = query;
        el.dispatchEvent(new Event('input', {{ bubbles: true }}));
      }} else {{
        const sel = window.getSelection();
        if (sel) {{
          const range = document.createRange();
          range.selectNodeContents(el);
          sel.removeAllRanges();
          sel.addRange(range);
        }}
        let inserted = false;
        try {{
          inserted = document.execCommand('insertText', false, query);
        }} catch (_) {{
          inserted = false;
        }}
        if (!inserted) {{
          el.textContent = query;
          el.dispatchEvent(new InputEvent('input', {{ bubbles: true, inputType: 'insertText', data: query }}));
        }}
      }}
    }} catch (_) {{}}

    let sendAttempts = 0;
    const trySend = () => {{
      const btn = findSendBtn();
      if (btn) {{
        btn.click();
        return;
      }}
      sendAttempts += 1;
      if (sendAttempts >= 12) {{
        try {{
          el.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }}));
          el.dispatchEvent(new KeyboardEvent('keyup', {{ key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }}));
        }} catch (_) {{}}
        return;
      }}
      setTimeout(trySend, 125);
    }};
    setTimeout(trySend, 140);
  }};

  let attempts = 0;
  const poll = () => {{
    const el = findComposer();
    if (el) {{
      submitInto(el);
      return;
    }}
    attempts += 1;
    if (attempts < 30) {{
      setTimeout(poll, 120);
    }}
  }};
  poll();
}})();
"""


class JarvisCustomBridge:
    """pywebview JS API bridge for the custom Quick-View UI (mode == 'api')."""

    def __init__(self, popup: GeminiPopup, store: ChatStore) -> None:
        self._popup = popup
        self._store = store
        self._cancel_event: threading.Event | None = None
        self._gen_lock = threading.Lock()

    def get_init_state(self) -> dict[str, Any]:
        api_cfg = self._popup.api_cfg
        models = api_cfg.get("models")
        if not isinstance(models, list) or not models:
            models = [DEFAULT_MODEL, "gemini-3.5-flash", "gemini-4-helium", "gemini-helium"]
        return {
            "configured": bool(resolve_api_key(api_cfg)),
            "model": str(api_cfg.get("model", DEFAULT_MODEL)),
            "models": [str(m) for m in models],
            "chats": self._store.list_chats(),
            "expanded": self._popup.is_expanded,
            "pinned": self._popup.pinned,
        }

    def refresh_models(self) -> dict[str, Any]:
        api_cfg = self._popup.api_cfg
        api_key = resolve_api_key(api_cfg)
        configured_models = [
            str(m)
            for m in (api_cfg.get("models") or [DEFAULT_MODEL, "gemini-3.5-flash", "gemini-4-helium", "gemini-helium"])
        ]
        active_model = str(api_cfg.get("model", DEFAULT_MODEL))
        if not api_key:
            return {"ok": False, "models": configured_models, "model": active_model}
        try:
            live = list_models(api_key)
        except Exception as exc:
            log.warning("Could not refresh Gemini models: %s", exc)
            return {"ok": False, "models": configured_models, "model": active_model, "error": str(exc)}

        merged: list[str] = []
        for name in [active_model, DEFAULT_MODEL, *live, *configured_models]:
            clean = str(name or "").strip()
            if clean and clean not in merged:
                merged.append(clean)
        api_cfg["models"] = merged
        return {"ok": True, "models": merged, "model": active_model}

    def list_chats(self) -> list[dict[str, Any]]:
        return self._store.list_chats()

    def load_chat(self, chat_id: str) -> dict[str, Any] | None:
        return self._store.get_chat(str(chat_id or ""))

    def delete_chat(self, chat_id: str) -> dict[str, Any]:
        self._store.delete_chat(str(chat_id or ""))
        return {"ok": True, "chats": self._store.list_chats()}

    def new_chat(self) -> dict[str, Any]:
        self.stop_generation()
        return {"ok": True, "chats": self._store.list_chats()}

    def set_model(self, model: str) -> dict[str, Any]:
        clean = str(model or "").strip()
        if not clean:
            return {"ok": False}
        self._popup.api_cfg["model"] = clean
        try:
            cfg = load_config(self._popup.config_path)
            cfg.setdefault("api", {})["model"] = clean
            save_config(cfg, self._popup.config_path)
        except Exception:
            log.exception("Failed to save selected model")
        return {"ok": True, "model": clean}

    def set_api_key(self, key: str) -> dict[str, Any]:
        clean = str(key or "").strip()
        if not clean:
            return {"ok": False, "error": "API key cannot be empty."}
        self._popup.api_cfg["gemini_api_key"] = clean
        try:
            cfg = load_config(self._popup.config_path)
            cfg.setdefault("api", {})["gemini_api_key"] = clean
            save_config(cfg, self._popup.config_path)
        except Exception as exc:
            log.exception("Failed to save API key to config.json")
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "configured": True}

    def stop_generation(self) -> dict[str, Any]:
        with self._gen_lock:
            if self._cancel_event is not None:
                self._cancel_event.set()
        return {"ok": True}

    def send_message(
        self,
        chat_id: str | None,
        prompt: str,
        model: str | None = None,
    ) -> dict[str, Any]:
        text = str(prompt or "").strip()
        if not text:
            return {"ok": False, "error": "Message cannot be empty."}

        active_model = str(model or self._popup.api_cfg.get("model", DEFAULT_MODEL)).strip()
        chat = self._store.get_chat(chat_id) if chat_id else None
        if chat is None:
            chat = self._store.create_chat(model=active_model)
        cid = str(chat["id"])
        self._store.update_chat_model(cid, active_model)
        self._store.append_message(cid, "user", text)

        api_key = resolve_api_key(self._popup.api_cfg)
        if not api_key:
            return {
                "ok": False,
                "chat_id": cid,
                "chats": self._store.list_chats(),
                "error": "No Gemini API key configured. Click the gear icon (⚙) above to add your key.",
            }

        self.stop_generation()
        cancel_event = threading.Event()
        with self._gen_lock:
            self._cancel_event = cancel_event

        msg_id = uuid.uuid4().hex[:10]
        contents = self._store.to_gemini_contents(cid)
        system_prompt = str(self._popup.api_cfg.get("system_prompt", ""))

        def _worker() -> None:
            def _on_chunk(delta: str) -> None:
                self._popup.emit_js(
                    f"window.__jarvisStreamChunk && window.__jarvisStreamChunk("
                    f"{json.dumps(cid)}, {json.dumps(msg_id)}, {json.dumps(delta)});"
                )

            def _on_done(full_text: str, cancelled: bool) -> None:
                if full_text:
                    self._store.append_message(cid, "model", full_text)
                updated_chats = self._store.list_chats()
                self._popup.emit_js(
                    f"window.__jarvisStreamDone && window.__jarvisStreamDone("
                    f"{json.dumps(cid)}, {json.dumps(msg_id)}, {json.dumps(full_text)}, "
                    f"{'true' if cancelled else 'false'}, {json.dumps(updated_chats)});"
                )

            def _on_error(err_msg: str) -> None:
                self._popup.emit_js(
                    f"window.__jarvisStreamError && window.__jarvisStreamError("
                    f"{json.dumps(cid)}, {json.dumps(msg_id)}, {json.dumps(err_msg)});"
                )

            stream_chat(
                api_key=api_key,
                model=active_model,
                system_prompt=system_prompt,
                contents=contents,
                on_chunk=_on_chunk,
                on_done=_on_done,
                on_error=_on_error,
                cancel_event=cancel_event,
            )

        threading.Thread(target=_worker, name="JarvisGeminiStream", daemon=True).start()
        return {
            "ok": True,
            "chat_id": cid,
            "msg_id": msg_id,
            "chats": self._store.list_chats(),
        }

    def expand(self) -> dict[str, Any]:
        self._popup.expand(animate=True)
        return {"ok": True}

    def collapse(self) -> dict[str, Any]:
        self._popup.collapse()
        return {"ok": True}

    def hide(self) -> dict[str, Any]:
        self._popup.hide()
        return {"ok": True}

    def toggle_pin(self) -> dict[str, Any]:
        self._popup.toggle_pin()
        return {"ok": True, "pinned": self._popup.pinned}

    def start_drag(self) -> dict[str, Any]:
        # Disabled intentionally to prevent modal SC_MOVE mouse-sticking on hover
        return {"ok": False}

    def open_external_url(self, url: str) -> dict[str, Any]:
        u = str(url or "").strip()
        if u.startswith(("https://", "http://")):
            webbrowser.open(u)
            return {"ok": True}
        return {"ok": False}


class GeminiPopup:
    """Manages the two-state (compact bar -> expanded chat) WebView2 popup window."""

    def __init__(
        self,
        cfg: dict[str, Any],
        *,
        config_path: Path | str | None = None,
        smoke_test: bool = False,
        on_ready: Callable[[], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.config_path = Path(config_path) if config_path is not None else DEFAULT_CONFIG_PATH
        self.mode = str(cfg.get("mode", "api")).strip().lower()
        self.web_cfg = cfg.get("web", {})
        self.api_cfg = cfg.get("api", {})
        self.window_cfg = cfg.get("window", {})
        self.smoke_test = smoke_test
        self._on_ready = on_ready
        self._ready_fired = False
        self._temp_profile_dir: str | None = None

        self.pinned = False
        self._quitting = False
        self._start_compact = bool(self.window_cfg.get("start_compact", True))
        self._expanded = not self._start_compact
        self._visible = not bool(self.window_cfg.get("start_hidden", False))
        self._last_state_change_at = 0.0
        self._dpi_scale = 1.0

        self._header_bar_attached = False
        self._compact_bar_attached = False
        self._header_bar: Any = None
        self._compact_panel: Any = None
        self._compact_input: Any = None
        self._pin_btn: Any = None
        self._form: Any = None
        self._hwnd: int = 0
        self._window: Any = None
        self._expand_timer: Any = None
        self._webview_controls: list[Any] = []
        self._smoke_done = threading.Event()

        self._chat_store: ChatStore | None = None
        self._js_api: JarvisCustomBridge | None = None
        if self.mode == "api":
            if self.smoke_test:
                tmp_chats = Path(tempfile.gettempdir()) / f"jarvis_smoke_chats_{os.getpid()}.json"
                self._chat_store = ChatStore(tmp_chats)
            else:
                chats_path = resolve_path(self.api_cfg.get("chats_file", "data/chats.json"))
                self._chat_store = ChatStore(chats_path)
            self._js_api = JarvisCustomBridge(self, self._chat_store)

        self._delegates: list[Any] = []
        self._tooltips: list[Any] = []

    @property
    def is_visible(self) -> bool:
        return self._visible

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    @property
    def hwnd(self) -> int:
        return self._hwnd

    def _compact_height_dip(self) -> int:
        return int(self.window_cfg.get("compact_height", 64))

    def _expanded_height_dip(self) -> int:
        return int(self.window_cfg.get("expanded_height", self.window_cfg.get("height", 460)))

    def _px(self, dips: float) -> int:
        return max(1, int(round(dips * self._dpi_scale)))

    def _get_target_url(self) -> str:
        if self.mode == "api":
            return resolve_path("ui/jarvis_popup.html").as_uri()
        return str(self.web_cfg.get("url", "https://gemini.google.com/app"))

    def _is_auth_url(self) -> bool:
        if self.mode != "web" or self._window is None:
            return False
        try:
            current = str(self._window.get_current_url() or "").lower()
            return any(host in current for host in AUTH_HOST_SUBSTRINGS)
        except Exception:
            return False

    def emit_js(self, script: str) -> None:
        """Evaluate JS asynchronously on a worker thread so the UI thread can never deadlock."""
        win = self._window
        if win is None:
            return

        def _run() -> None:
            try:
                win.evaluate_js(script)
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

    def _invoke_ui(self, fn: Any) -> None:
        form = self._form
        if form is None:
            return
        try:
            import System  # type: ignore

            if form.IsDisposed:
                return
            if form.InvokeRequired:
                form.BeginInvoke(System.Action(fn))
            else:
                fn()
        except Exception:
            log.exception("Failed to marshal call to UI thread")

    def _get_hwnd_from_control(self, ctrl: Any) -> int:
        try:
            return int(ctrl.Handle.ToInt64())
        except Exception:
            try:
                return int(ctrl.Handle)
            except Exception:
                return 0

    def _focus_webview_control(self) -> None:
        form = self._form
        if form is None or form.IsDisposed:
            return
        try:
            form.Activate()
        except Exception:
            pass
        for ctrl in self._webview_controls:
            try:
                ctrl.Focus()
            except Exception:
                pass

    def start_drag(self) -> None:
        self._invoke_ui(lambda: begin_window_drag(self._hwnd) if self._hwnd else None)

    def _make_flat_button(
        self,
        winforms: Any,
        drawing: Any,
        label: str,
        tooltip_text: str,
        handler: Any,
        *,
        width_dip: int = 30,
        height_dip: int = 28,
        font_size: float = 10.0,
        hover_color: tuple[int, int, int] = BG_HOVER,
        fg_color: tuple[int, int, int] = TEXT_MUTED,
        margin_dip: tuple[int, int, int, int] = (1, 0, 1, 0),
    ) -> Any:
        btn = winforms.Button()
        btn.Text = label
        btn.Width = self._px(width_dip)
        btn.Height = self._px(height_dip)
        btn.FlatStyle = winforms.FlatStyle.Flat
        btn.FlatAppearance.BorderSize = 0
        btn.FlatAppearance.MouseOverBackColor = drawing.Color.FromArgb(*hover_color)
        btn.FlatAppearance.MouseDownBackColor = drawing.Color.FromArgb(*BG_ACTIVE)
        btn.BackColor = drawing.Color.Transparent
        btn.ForeColor = drawing.Color.FromArgb(*fg_color)
        btn.Font = drawing.Font("Segoe UI Symbol", font_size, drawing.FontStyle.Regular)
        btn.TextAlign = drawing.ContentAlignment.MiddleCenter
        btn.Margin = winforms.Padding(
            self._px(margin_dip[0]),
            self._px(margin_dip[1]),
            self._px(margin_dip[2]),
            self._px(margin_dip[3]),
        )
        btn.TabStop = False
        btn.Cursor = winforms.Cursors.Hand

        def _click(sender: Any, args: Any) -> None:
            handler()

        btn.Click += _click
        self._delegates.append(_click)

        tip = winforms.ToolTip()
        tip.SetToolTip(btn, tooltip_text)
        self._tooltips.append(tip)
        return btn

    def _make_send_button(self, winforms: Any, drawing: Any, handler: Any) -> Any:
        """Custom-painted circular blue Send button for web mode compact bar."""
        size = self._px(34)
        btn = winforms.Button()
        btn.Text = ""
        btn.Width = size
        btn.Height = size
        btn.FlatStyle = winforms.FlatStyle.Flat
        btn.FlatAppearance.BorderSize = 0
        btn.FlatAppearance.MouseOverBackColor = drawing.Color.FromArgb(*BG_DARK)
        btn.FlatAppearance.MouseDownBackColor = drawing.Color.FromArgb(*BG_DARK)
        btn.BackColor = drawing.Color.FromArgb(*BG_DARK)
        btn.TabStop = False
        btn.Cursor = winforms.Cursors.Hand
        btn.Margin = winforms.Padding(self._px(4), 0, self._px(2), 0)

        hover_state = {"hover": False}

        def _enter(sender: Any, args: Any) -> None:
            hover_state["hover"] = True
            btn.Invalidate()

        def _leave(sender: Any, args: Any) -> None:
            hover_state["hover"] = False
            btn.Invalidate()

        def _paint(sender: Any, e: Any) -> None:
            g = e.Graphics
            g.SmoothingMode = drawing.Drawing2D.SmoothingMode.AntiAlias
            g.Clear(drawing.Color.FromArgb(*BG_DARK))

            color = ACCENT_BLUE_HOVER if hover_state["hover"] else ACCENT_BLUE
            brush = drawing.SolidBrush(drawing.Color.FromArgb(*color))
            try:
                pad = max(1, self._px(1))
                d = min(btn.Width, btn.Height) - pad * 2
                g.FillEllipse(brush, pad, pad, d, d)
            finally:
                brush.Dispose()

            pen = drawing.Pen(drawing.Color.White, max(1.6, float(self._px(2))))
            pen.StartCap = drawing.Drawing2D.LineCap.Round
            pen.EndCap = drawing.Drawing2D.LineCap.Round
            pen.LineJoin = drawing.Drawing2D.LineJoin.Round
            try:
                cx = btn.Width / 2.0
                cy = btn.Height / 2.0
                span = d * 0.23
                g.DrawLine(pen, float(cx - span), float(cy), float(cx + span), float(cy))
                g.DrawLine(pen, float(cx + span * 0.12), float(cy - span * 0.85), float(cx + span), float(cy))
                g.DrawLine(pen, float(cx + span * 0.12), float(cy + span * 0.85), float(cx + span), float(cy))
            finally:
                pen.Dispose()

        def _click(sender: Any, args: Any) -> None:
            handler()

        btn.MouseEnter += _enter
        btn.MouseLeave += _leave
        btn.Paint += _paint
        btn.Click += _click
        self._delegates.extend([_enter, _leave, _paint, _click])

        tip = winforms.ToolTip()
        tip.SetToolTip(btn, "Send (Enter)")
        self._tooltips.append(tip)
        return btn

    def _build_header_bar(self, winforms: Any, drawing: Any) -> Any:
        bar = winforms.Panel()
        bar.Height = self._px(36)
        bar.Dock = winforms.DockStyle.Top
        bar.BackColor = drawing.Color.FromArgb(*BG_DARK)
        bar.Padding = winforms.Padding(self._px(12), 0, self._px(6), 0)

        sep = winforms.Panel()
        sep.Height = max(1, self._px(1))
        sep.Dock = winforms.DockStyle.Bottom
        sep.BackColor = drawing.Color.FromArgb(*BORDER_SUBTLE)
        bar.Controls.Add(sep)

        title = winforms.Label()
        title.Text = "✦ Gemini"
        title.ForeColor = drawing.Color.FromArgb(*TEXT_PRIMARY)
        title.Font = drawing.Font("Segoe UI", 9.5, drawing.FontStyle.Regular)
        title.AutoSize = False
        title.Dock = winforms.DockStyle.Fill
        title.TextAlign = drawing.ContentAlignment.MiddleLeft
        title.Cursor = winforms.Cursors.SizeAll

        def on_drag(sender: Any, args: Any) -> None:
            if args.Button == winforms.MouseButtons.Left and self._hwnd:
                begin_window_drag(self._hwnd)

        bar.MouseDown += on_drag
        title.MouseDown += on_drag
        self._delegates.append(on_drag)

        btn_panel = winforms.FlowLayoutPanel()
        btn_panel.Dock = winforms.DockStyle.Right
        btn_panel.AutoSize = True
        btn_panel.AutoSizeMode = winforms.AutoSizeMode.GrowAndShrink
        btn_panel.WrapContents = False
        btn_panel.FlowDirection = winforms.FlowDirection.LeftToRight
        btn_panel.BackColor = drawing.Color.Transparent
        btn_panel.Padding = winforms.Padding(0, self._px(4), 0, 0)

        history_btn = self._make_flat_button(
            winforms, drawing, "☰", "Chat history", self.toggle_history, width_dip=28, height_dip=26, font_size=9.5
        )
        new_btn = self._make_flat_button(
            winforms, drawing, "+", "New chat", self.new_chat, width_dip=28, height_dip=26, font_size=11.0
        )
        compact_btn = self._make_flat_button(
            winforms, drawing, "—", "Collapse to quick bar", self.collapse, width_dip=28, height_dip=26, font_size=9.0
        )
        pin_btn = self._make_flat_button(
            winforms, drawing, "Pin", "Pin open (disable auto-hide)", self.toggle_pin, width_dip=36, height_dip=26, font_size=8.2
        )
        pin_btn.Font = drawing.Font("Segoe UI", 8.2, drawing.FontStyle.Regular)
        hide_btn = self._make_flat_button(
            winforms, drawing, "✕", "Close (Esc)", self.hide, width_dip=28, height_dip=26, font_size=9.0, hover_color=CLOSE_RED
        )

        self._pin_btn = pin_btn
        btn_panel.Controls.Add(history_btn)
        btn_panel.Controls.Add(new_btn)
        btn_panel.Controls.Add(compact_btn)
        btn_panel.Controls.Add(pin_btn)
        btn_panel.Controls.Add(hide_btn)

        bar.Controls.Add(title)
        bar.Controls.Add(btn_panel)
        title.BringToFront()
        return bar

    def _build_compact_bar(self, winforms: Any, drawing: Any) -> Any:
        bar_h = self._px(self._compact_height_dip())
        panel = winforms.Panel()
        panel.Height = bar_h
        panel.Dock = winforms.DockStyle.Bottom
        panel.BackColor = drawing.Color.FromArgb(*BG_DARK)
        panel.Padding = winforms.Padding(self._px(10), 0, self._px(8), 0)

        def on_drag(sender: Any, args: Any) -> None:
            if args.Button == winforms.MouseButtons.Left and self._hwnd:
                begin_window_drag(self._hwnd)

        panel.MouseDown += on_drag
        self._delegates.append(on_drag)

        left_panel = winforms.Panel()
        left_panel.Dock = winforms.DockStyle.Left
        left_panel.Width = self._px(62)
        left_panel.BackColor = drawing.Color.Transparent

        spark = winforms.Label()
        spark.Text = "✦"
        spark.ForeColor = drawing.Color.FromArgb(*ACCENT_BLUE_HOVER)
        spark.Font = drawing.Font("Segoe UI Symbol", 12.0, drawing.FontStyle.Regular)
        spark.AutoSize = False
        spark.Width = self._px(26)
        spark.Height = bar_h
        spark.Left = 0
        spark.Top = 0
        spark.TextAlign = drawing.ContentAlignment.MiddleCenter
        spark.Cursor = winforms.Cursors.SizeAll
        spark.MouseDown += on_drag

        hist_btn = self._make_flat_button(
            winforms, drawing, "☰", "Open chat history", self.open_history, width_dip=30, height_dip=30, font_size=10.5
        )
        hist_btn.Left = self._px(28)
        hist_btn.Top = max(0, (bar_h - hist_btn.Height) // 2)

        left_panel.Controls.Add(spark)
        left_panel.Controls.Add(hist_btn)

        right_panel = winforms.Panel()
        right_panel.Dock = winforms.DockStyle.Right
        right_panel.Width = self._px(104)
        right_panel.BackColor = drawing.Color.Transparent

        def _submit_from_bar() -> None:
            text = str(self._compact_input.Text or "").strip() if self._compact_input is not None else ""
            if self._compact_input is not None:
                self._compact_input.Text = ""
            self.submit_compact_query(text)

        send_btn = self._make_send_button(winforms, drawing, _submit_from_bar)
        expand_btn = self._make_flat_button(
            winforms, drawing, "⤢", "Expand chat", self.expand, width_dip=28, height_dip=30, font_size=10.5
        )
        close_btn = self._make_flat_button(
            winforms, drawing, "✕", "Close (Esc)", self.hide, width_dip=28, height_dip=30, font_size=9.5, hover_color=CLOSE_RED
        )

        send_btn.Left = self._px(4)
        send_btn.Top = max(0, (bar_h - send_btn.Height) // 2)
        expand_btn.Left = send_btn.Left + send_btn.Width + self._px(4)
        expand_btn.Top = max(0, (bar_h - expand_btn.Height) // 2)
        close_btn.Left = expand_btn.Left + expand_btn.Width + self._px(2)
        close_btn.Top = max(0, (bar_h - close_btn.Height) // 2)

        right_panel.Controls.Add(send_btn)
        right_panel.Controls.Add(expand_btn)
        right_panel.Controls.Add(close_btn)

        input_host = winforms.Panel()
        input_host.Dock = winforms.DockStyle.Fill
        input_host.BackColor = drawing.Color.FromArgb(*BG_DARK)
        input_host.Padding = winforms.Padding(self._px(6), 0, self._px(6), 0)

        tb = winforms.TextBox()
        tb.BorderStyle = getattr(winforms.BorderStyle, "None")
        tb.BackColor = drawing.Color.FromArgb(*BG_DARK)
        tb.ForeColor = drawing.Color.FromArgb(*TEXT_PRIMARY)
        tb.Font = drawing.Font("Segoe UI", 10.5, drawing.FontStyle.Regular)
        tb.Multiline = False
        tb.WordWrap = False
        tb.Anchor = winforms.AnchorStyles.Left | winforms.AnchorStyles.Right

        def _center_tb(sender: Any = None, args: Any = None) -> None:
            tb.Left = self._px(6)
            tb.Width = max(40, input_host.ClientSize.Width - self._px(12))
            tb.Top = max(0, (input_host.ClientSize.Height - tb.Height) // 2)

        input_host.Resize += _center_tb
        input_host.Click += lambda s, a: tb.Focus()
        self._delegates.append(_center_tb)

        def _on_keydown(sender: Any, args: Any) -> None:
            if args.KeyCode == winforms.Keys.Return and not args.Shift:
                args.SuppressKeyPress = True
                args.Handled = True
                _submit_from_bar()
            elif args.KeyCode == winforms.Keys.Escape:
                args.SuppressKeyPress = True
                args.Handled = True
                self.hide()

        tb.KeyDown += _on_keydown
        self._delegates.append(_on_keydown)

        input_host.Controls.Add(tb)
        self._compact_input = tb

        def _apply_placeholder(sender: Any = None, args: Any = None) -> None:
            tb_hwnd = self._get_hwnd_from_control(tb)
            if tb_hwnd:
                set_textbox_placeholder(tb_hwnd, "Ask Gemini anything...", show_when_focused=True)

        tb.HandleCreated += _apply_placeholder
        self._delegates.append(_apply_placeholder)

        panel.Controls.Add(input_host)
        panel.Controls.Add(left_panel)
        panel.Controls.Add(right_panel)
        input_host.BringToFront()
        _center_tb()
        return panel

    def _attach_chrome(self, form: Any) -> None:
        import System.Drawing as Drawing  # type: ignore
        import System.Windows.Forms as WinForms  # type: ignore

        form.BackColor = Drawing.Color.FromArgb(*BG_DARK)
        # Allow compact Red Box height below pywebview's default minimum height
        form.MinimumSize = Drawing.Size(self._px(200), self._px(48))

        self._webview_controls = [form.Controls[i] for i in range(form.Controls.Count)]

        # In API mode, the custom HTML/CSS/JS UI renders the entire window with zero seam
        if self.mode == "api" or not self.window_cfg.get("show_control_bar", True):
            return

        if not self._header_bar_attached:
            self._header_bar = self._build_header_bar(WinForms, Drawing)
            self._header_bar.Visible = self._expanded
            form.Controls.Add(self._header_bar)
            self._header_bar_attached = True

        if not self._compact_bar_attached:
            self._compact_panel = self._build_compact_bar(WinForms, Drawing)
            self._compact_panel.Visible = not self._expanded
            form.Controls.Add(self._compact_panel)
            self._compact_bar_attached = True

        for ctrl in self._webview_controls:
            ctrl.BringToFront()

        self._update_pin_button()
        log.info("Attached two-state WinForms chrome for web mode (dpi_scale=%.2f)", self._dpi_scale)

    def _update_pin_button(self) -> None:
        if self.mode == "api":
            self.emit_js(
                f"window.__jarvisSetPinned && window.__jarvisSetPinned({'true' if self.pinned else 'false'});"
            )
            return
        btn = self._pin_btn
        if btn is None:
            return
        try:
            import System.Drawing as Drawing  # type: ignore

            if self.pinned:
                btn.BackColor = Drawing.Color.FromArgb(*PIN_ACTIVE_BG)
                btn.ForeColor = Drawing.Color.FromArgb(*PIN_ACTIVE_FG)
            else:
                btn.BackColor = Drawing.Color.Transparent
                btn.ForeColor = Drawing.Color.FromArgb(*TEXT_MUTED)
        except Exception:
            pass

    def _focus_compact_input(self) -> None:
        if self.mode == "api":
            self._focus_webview_control()
            self.emit_js("window.__jarvisSetState && window.__jarvisSetState('compact', true);")
            return
        tb = self._compact_input
        if tb is None:
            return
        try:
            tb.Focus()
            tb.SelectionStart = len(str(tb.Text or ""))
            tb_hwnd = self._get_hwnd_from_control(tb)
            if tb_hwnd:
                set_textbox_placeholder(tb_hwnd, "Ask Gemini anything...", show_when_focused=True)
        except Exception:
            pass

    def _focus_composer(self) -> None:
        if self.mode == "api":
            self._focus_webview_control()
            self.emit_js("window.__jarvisSetState && window.__jarvisSetState('expanded', true);")
            return
        if not self.web_cfg.get("auto_focus_input", True) or self._window is None:
            return
        try:
            self._window.evaluate_js(FOCUS_GEMINI_JS)
        except Exception:
            pass

    def _inject_minimal_css(self) -> None:
        if self.mode != "web" or self._window is None:
            return
        try:
            self._window.evaluate_js(MINIMAL_CSS_JS)
        except Exception:
            pass

    def _maybe_collapse_sidebar(self) -> None:
        if self.mode == "web" and self.web_cfg.get("collapse_sidebar", False) and self._window is not None:
            try:
                self._window.evaluate_js(COLLAPSE_SIDEBAR_JS)
            except Exception:
                pass

    def _stop_expand_timer(self) -> None:
        if self._expand_timer is not None:
            try:
                self._expand_timer.Stop()
                self._expand_timer.Dispose()
            except Exception:
                pass
            self._expand_timer = None

    def _on_form_deactivate(self, sender: Any, args: Any) -> None:
        if self.smoke_test or self._quitting or self.pinned:
            return
        if not self.window_cfg.get("auto_hide_on_blur", True):
            return
        if (time.monotonic() - self._last_state_change_at) < 0.35:
            return
        if self._is_auth_url():
            return
        self.hide()

    def _on_form_closing(self, sender: Any, args: Any) -> None:
        if self._quitting or self.smoke_test:
            return
        try:
            import System.Windows.Forms as WinForms  # type: ignore

            if args.CloseReason == WinForms.CloseReason.UserClosing:
                args.Cancel = True
                self.hide()
        except Exception:
            pass

    def _on_loaded(self) -> None:
        log.info("Popup content loaded (mode=%s)", self.mode)
        if self.mode == "web":
            self._inject_minimal_css()
            self._maybe_collapse_sidebar()
            if self._is_auth_url() and not self._expanded and not self.smoke_test:
                self.expand(animate=False)
            elif self._visible and self._expanded:
                self._focus_composer()
        else:
            mode_str = "expanded" if self._expanded else "compact"
            self.emit_js(f"window.__jarvisSetState && window.__jarvisSetState('{mode_str}', {'true' if self._visible else 'false'});")
            if self._visible:
                self._invoke_ui(self._focus_webview_control)

        if self.smoke_test:
            self._finish_smoke_test()

    def _on_shown(self) -> None:
        try:
            form = self._window.native
            self._form = form

            def _init_form() -> None:
                self._hwnd = self._get_hwnd_from_control(form)
                self._dpi_scale = get_system_dpi_scale()
                self._attach_chrome(form)

                always_on_top = bool(self.window_cfg.get("always_on_top", True))
                form.TopMost = always_on_top
                apply_window_styles(
                    self._hwnd,
                    rounded_corners=bool(self.window_cfg.get("rounded_corners", True)),
                    always_on_top=always_on_top,
                    hide_from_taskbar=True,
                )

                target_h = self._expanded_height_dip() if self._expanded else self._compact_height_dip()
                x, y, w, h = compute_popup_rect(self.window_cfg, height_override=target_h)
                start_hidden = bool(self.window_cfg.get("start_hidden", False)) and not self.smoke_test
                position_window(
                    self._hwnd,
                    x,
                    y,
                    w,
                    h,
                    always_on_top=always_on_top,
                    activate=not start_hidden,
                )

                form.Deactivate += self._on_form_deactivate
                form.FormClosing += self._on_form_closing
                self._delegates.extend([self._on_form_deactivate, self._on_form_closing])

                if start_hidden:
                    form.Hide()
                    self._visible = False
                else:
                    self._visible = True
                    self._last_state_change_at = time.monotonic()
                    force_foreground(self._hwnd, always_on_top=always_on_top)
                    if not self._expanded:
                        self._focus_compact_input()

                log.info(
                    "Popup initialized: mode=%s hwnd=%s rect=(%d,%d,%d,%d) expanded=%s visible=%s topmost=%s",
                    self.mode,
                    self._hwnd,
                    x,
                    y,
                    w,
                    h,
                    self._expanded,
                    self._visible,
                    is_window_topmost(self._hwnd),
                )

                if self._on_ready is not None and not self._ready_fired:
                    self._ready_fired = True
                    threading.Thread(target=self._on_ready, daemon=True).start()

            self._invoke_ui(_init_form)
        except Exception:
            log.exception("Error initializing native WinForms popup")

        if self.smoke_test:
            t = threading.Timer(3.5, self._finish_smoke_test)
            t.daemon = True
            t.start()

    def _finish_smoke_test(self) -> None:
        if self._smoke_done.is_set():
            return
        self._smoke_done.set()

        def _report_and_quit() -> None:
            time.sleep(0.3)
            work_area = get_work_area()
            compact_rect = get_window_rect(self._hwnd) if self._hwnd else (0, 0, 0, 0)
            topmost_compact = is_window_topmost(self._hwnd)

            ui_ready = False
            if self.mode == "api" and self._window is not None:
                try:
                    ui_ready = bool(self._window.evaluate_js("Boolean(window.__jarvisReady);"))
                except Exception:
                    ui_ready = False

            expanded_done = threading.Event()
            self._invoke_ui(lambda: (self._expand_impl(animate=False), expanded_done.set()))
            expanded_done.wait(timeout=2.0)
            time.sleep(0.15)
            expanded_rect = get_window_rect(self._hwnd) if self._hwnd else (0, 0, 0, 0)
            topmost_expanded = is_window_topmost(self._hwnd)

            url = ""
            try:
                if self._window is not None:
                    url = str(self._window.get_current_url() or "")
            except Exception:
                url = ""

            print(f"MODE={self.mode}", flush=True)
            print(f"UI_READY={ui_ready}", flush=True)
            print(f"HWND={self._hwnd}", flush=True)
            print(f"DPI_SCALE={self._dpi_scale}", flush=True)
            print(f"WORK_AREA={work_area}", flush=True)
            print(f"COMPACT_RECT={compact_rect}", flush=True)
            print(f"COMPACT_BAR_ATTACHED={self._compact_bar_attached}", flush=True)
            print(f"HEADER_BAR_ATTACHED={self._header_bar_attached}", flush=True)
            print(f"TOPMOST={topmost_compact}", flush=True)
            print(f"EXPANDED_RECT={expanded_rect}", flush=True)
            print(f"TOPMOST_AFTER_EXPAND={topmost_expanded}", flush=True)
            print(f"URL={url}", flush=True)
            self.quit()

        threading.Thread(target=_report_and_quit, daemon=True).start()

    def _expand_impl(self, *, animate: bool | None = None) -> None:
        form = self._form
        if form is None or form.IsDisposed:
            return
        self._stop_expand_timer()
        self._last_state_change_at = time.monotonic()

        always_on_top = bool(self.window_cfg.get("always_on_top", True))
        should_animate = (
            bool(self.window_cfg.get("animate_expand", True))
            if animate is None
            else bool(animate)
        )
        if self.smoke_test:
            should_animate = False

        tx, ty, tw, th = compute_popup_rect(self.window_cfg, height_override=self._expanded_height_dip())
        _, _, _, cur_h_px = compute_popup_rect(self.window_cfg, height_override=self._compact_height_dip())
        bottom_edge = ty + th

        was_expanded = self._expanded
        self._expanded = True
        if self.mode == "api":
            self.emit_js("window.__jarvisSetState && window.__jarvisSetState('expanded', false);")
        else:
            if self._compact_panel is not None:
                self._compact_panel.Visible = False
            if self._header_bar is not None:
                self._header_bar.Visible = True

        if not should_animate or was_expanded or not self._visible:
            form.TopMost = always_on_top
            position_window(self._hwnd, tx, ty, tw, th, always_on_top=always_on_top, activate=True)
            force_foreground(self._hwnd, always_on_top=always_on_top)
            return

        import System.Windows.Forms as WinForms  # type: ignore

        steps = 6
        state = {"step": 0}
        timer = WinForms.Timer()
        timer.Interval = 14
        self._expand_timer = timer

        def _tick(sender: Any, args: Any) -> None:
            state["step"] += 1
            frac = min(1.0, state["step"] / float(steps))
            eased = 1.0 - (1.0 - frac) ** 3
            h = int(round(cur_h_px + (th - cur_h_px) * eased))
            y = bottom_edge - h
            position_window(self._hwnd, tx, y, tw, h, always_on_top=always_on_top, activate=True)
            if frac >= 1.0:
                self._stop_expand_timer()
                form.TopMost = always_on_top
                force_foreground(self._hwnd, always_on_top=always_on_top)

        timer.Tick += _tick
        self._delegates.append(_tick)
        timer.Start()

    def expand(self, animate: bool | None = None) -> None:
        def _do() -> None:
            self._expand_impl(animate=animate)
            t = threading.Timer(0.16, lambda: self._invoke_ui(self._focus_composer))
            t.daemon = True
            t.start()

        self._invoke_ui(_do)

    def collapse(self) -> None:
        def _do() -> None:
            form = self._form
            if form is None or form.IsDisposed:
                return
            self._stop_expand_timer()
            self._last_state_change_at = time.monotonic()
            self._expanded = False
            if self.mode == "api":
                self.emit_js("window.__jarvisSetState && window.__jarvisSetState('compact', true);")
            else:
                if self._header_bar is not None:
                    self._header_bar.Visible = False
                if self._compact_panel is not None:
                    self._compact_panel.Visible = True

            always_on_top = bool(self.window_cfg.get("always_on_top", True))
            form.TopMost = always_on_top
            x, y, w, h = compute_popup_rect(self.window_cfg, height_override=self._compact_height_dip())
            position_window(self._hwnd, x, y, w, h, always_on_top=always_on_top, activate=True)
            force_foreground(self._hwnd, always_on_top=always_on_top)
            self._focus_compact_input()

        self._invoke_ui(_do)

    def submit_compact_query(self, query: str) -> None:
        text = str(query or "").strip()
        self.expand(animate=True)
        if not text:
            return

        def _send() -> None:
            time.sleep(0.18)
            if self._window is None:
                return
            try:
                self._window.evaluate_js(_build_submit_gemini_js(text))
            except Exception:
                log.exception("Failed to submit compact query to WebView2")

        threading.Thread(target=_send, daemon=True).start()

    def open_history(self) -> None:
        was_compact = not self._expanded
        self.expand(animate=was_compact)

        def _toggle() -> None:
            time.sleep(0.2 if was_compact else 0.02)
            if self._window is None:
                return
            try:
                if self.mode == "api":
                    self.emit_js("window.__jarvisToggleHistory && window.__jarvisToggleHistory();")
                else:
                    self._window.evaluate_js(TOGGLE_HISTORY_JS)
            except Exception:
                log.exception("Failed to open chat history")

        threading.Thread(target=_toggle, daemon=True).start()

    def toggle_history(self) -> None:
        self.open_history()

    def show(self) -> None:
        def _do() -> None:
            form = self._form
            if form is None or form.IsDisposed:
                return
            self._stop_expand_timer()
            self._last_state_change_at = time.monotonic()

            if self._is_auth_url():
                self._expanded = True
            elif self._start_compact and not self.pinned:
                self._expanded = False

            if self.mode == "api":
                mode_str = "expanded" if self._expanded else "compact"
                self.emit_js(f"window.__jarvisSetState && window.__jarvisSetState('{mode_str}', false);")
            else:
                if self._header_bar is not None:
                    self._header_bar.Visible = self._expanded
                if self._compact_panel is not None:
                    self._compact_panel.Visible = not self._expanded

            always_on_top = bool(self.window_cfg.get("always_on_top", True))
            form.TopMost = always_on_top
            target_h = self._expanded_height_dip() if self._expanded else self._compact_height_dip()
            x, y, w, h = compute_popup_rect(self.window_cfg, height_override=target_h)

            form.Show()
            self._visible = True
            position_window(self._hwnd, x, y, w, h, always_on_top=always_on_top, activate=True)
            force_foreground(self._hwnd, always_on_top=always_on_top)

            if self._expanded:
                t = threading.Timer(0.12, lambda: self._invoke_ui(self._focus_composer))
                t.daemon = True
                t.start()
            else:
                t = threading.Timer(0.05, lambda: self._invoke_ui(self._focus_compact_input))
                t.daemon = True
                t.start()

        self._invoke_ui(_do)

    def hide(self) -> None:
        def _do() -> None:
            form = self._form
            if form is None or form.IsDisposed:
                return
            self._stop_expand_timer()
            form.Hide()
            self._visible = False
            if self._start_compact and not self.pinned:
                self._expanded = False

        self._invoke_ui(_do)

    def toggle(self) -> None:
        if self._visible:
            self.hide()
        else:
            self.show()

    def toggle_pin(self) -> None:
        self.set_pinned(not self.pinned)

    def set_pinned(self, pinned: bool) -> None:
        self.pinned = bool(pinned)

        def _do() -> None:
            self._update_pin_button()

        self._invoke_ui(_do)

    def reset_position(self) -> None:
        def _do() -> None:
            if not self._hwnd:
                return
            always_on_top = bool(self.window_cfg.get("always_on_top", True))
            target_h = self._expanded_height_dip() if self._expanded else self._compact_height_dip()
            x, y, w, h = compute_popup_rect(self.window_cfg, height_override=target_h)
            position_window(self._hwnd, x, y, w, h, always_on_top=always_on_top, activate=self._visible)

        self._invoke_ui(_do)

    def new_chat(self) -> None:
        if self._window is None:
            return
        if self.mode == "api":
            if self._js_api is not None:
                self._js_api.stop_generation()
            self.emit_js("window.__jarvisNewChat && window.__jarvisNewChat();")
        else:
            try:
                self._window.load_url(str(self.web_cfg.get("url", "https://gemini.google.com/app")))
            except Exception:
                log.exception("Failed to load new chat URL")

    def reload(self) -> None:
        if self._window is None:
            return
        try:
            self._window.evaluate_js("window.location.reload();")
        except Exception:
            log.exception("Failed to reload popup")

    def quit(self) -> None:
        self._quitting = True
        if self._js_api is not None:
            self._js_api.stop_generation()

        def _do() -> None:
            self._stop_expand_timer()
            if self._window is not None:
                try:
                    self._window.destroy()
                except Exception:
                    pass

        if self._form is not None:
            self._invoke_ui(_do)
        elif self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass

    def run(self) -> None:
        import webview  # type: ignore

        self._dpi_scale = get_system_dpi_scale()
        target_h = self._expanded_height_dip() if self._expanded else self._compact_height_dip()
        x, y, w, h = compute_popup_rect(self.window_cfg, height_override=target_h)
        if self.smoke_test:
            self._temp_profile_dir = tempfile.mkdtemp(prefix="jarvis_smoke_")
            profile_dir = self._temp_profile_dir
        else:
            profile_dir = str(resolve_path(self.web_cfg.get("profile_dir", "data/webview2_profile")))
            os.makedirs(profile_dir, exist_ok=True)

        self._window = webview.create_window(
            title="Jarvis · Gemini",
            url=self._get_target_url(),
            js_api=self._js_api,
            x=x,
            y=y,
            width=w,
            height=h,
            min_size=(200, 48),
            resizable=True,
            frameless=bool(self.window_cfg.get("frameless", True)),
            easy_drag=False,
            on_top=bool(self.window_cfg.get("always_on_top", True)),
            background_color="#18191C",
            hidden=bool(self.window_cfg.get("start_hidden", False)) and not self.smoke_test,
        )
        self._window.events.shown += self._on_shown
        self._window.events.loaded += self._on_loaded

        try:
            webview.start(
                gui="edgechromium",
                private_mode=False,
                storage_path=str(profile_dir),
                debug=False,
            )
        finally:
            if self._temp_profile_dir:
                shutil.rmtree(self._temp_profile_dir, ignore_errors=True)
                self._temp_profile_dir = None

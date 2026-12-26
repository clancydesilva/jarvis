"""Application wiring for Jarvis."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from jarvis.config import DEFAULT_CONFIG_PATH, load_config
from jarvis.hotkey import HotkeyManager
from jarvis.popup import GeminiPopup
from jarvis.tray import TrayController
from jarvis.win32_utils import enable_dpi_awareness

log = logging.getLogger("jarvis.app")


def configure_logging(*, debug: bool = False) -> None:
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def run_app(
    *,
    config_path: Path | str | None = None,
    start_hidden_override: bool = False,
    smoke_test: bool = False,
    debug: bool = False,
) -> int:
    configure_logging(debug=debug)
    enable_dpi_awareness()

    cfg_path = Path(config_path) if config_path is not None else DEFAULT_CONFIG_PATH
    cfg: dict[str, Any] = load_config(cfg_path)
    if start_hidden_override:
        cfg.setdefault("window", {})["start_hidden"] = True

    hotkey_mgr: HotkeyManager | None = None
    tray: TrayController | None = None

    def _quit_all() -> None:
        log.info("Shutting down Jarvis...")
        if hotkey_mgr is not None:
            hotkey_mgr.stop()
        if tray is not None:
            tray.stop()
        popup.quit()

    def _on_popup_ready() -> None:
        if hotkey_mgr is not None:
            hotkey_cfg = cfg.get("hotkey", {})
            cp = hotkey_cfg.get("copilot_key", {})
            fb = hotkey_cfg.get("fallback_hotkey", {})
            cp_mods = "ANY+" if cp.get("modifiers") is None else ("+".join(m.upper() for m in cp.get("modifiers", [])) + ("+" if cp.get("modifiers") else ""))
            fb_mods = "+".join(m.upper() for m in fb.get("modifiers", [])) + ("+" if fb.get("modifiers") else "")
            log.info(
                "Active hotkeys -> Copilot: %s%s (vk=%s, scan=%s) | Fallback: %s%s (vk=%s)",
                cp_mods,
                cp.get("vk_name", cp.get("vk_code")),
                cp.get("vk_code"),
                cp.get("scan_code"),
                fb_mods,
                fb.get("vk_name", fb.get("vk_code")),
                fb.get("vk_code"),
            )
            hotkey_mgr.start()

    popup = GeminiPopup(
        cfg,
        config_path=cfg_path,
        smoke_test=smoke_test,
        on_ready=_on_popup_ready if not smoke_test else None,
    )

    if not smoke_test:
        hotkey_mgr = HotkeyManager(
            cfg.get("hotkey", {}),
            hide_on_escape=bool(cfg.get("window", {}).get("hide_on_escape", True)),
            on_toggle=popup.toggle,
            on_tap=popup.handle_hotkey_tap,
            on_hold=popup.handle_hotkey_hold,
            on_escape=popup.hide,
            is_visible_cb=lambda: popup.is_visible,
            get_hwnd_cb=lambda: popup.hwnd,
        )

        tray = TrayController(
            config_path=cfg_path.resolve(),
            on_toggle=popup.toggle,
            on_toggle_pin=popup.toggle_pin,
            is_pinned_cb=lambda: popup.pinned,
            on_open_history=popup.open_history,
            on_new_chat=popup.new_chat,
            on_reload=popup.reload,
            on_reset_position=popup.reset_position,
            on_quit=_quit_all,
        )
        tray.start()

    try:
        popup.run()
    finally:
        if hotkey_mgr is not None:
            hotkey_mgr.stop()
        if tray is not None:
            tray.stop()

    return 0

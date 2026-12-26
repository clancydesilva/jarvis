"""Application wiring for J.A.R.V.I.S."""

from __future__ import annotations

import ctypes
import logging
from pathlib import Path
import sys
from typing import Any

from jarvis.config import DEFAULT_CONFIG_PATH, ensure_config_file, load_config
from jarvis.hotkey import HotkeyManager
from jarvis.popup import GeminiPopup
from jarvis.startup_utils import is_startup_enabled, toggle_startup
from jarvis.tray import TrayController
from jarvis.win32_utils import enable_dpi_awareness

log = logging.getLogger("jarvis.app")

MUTEX_NAME = "Local\\JarvisDesktopPopupSingleton"
ERROR_ALREADY_EXISTS = 183


def _acquire_single_instance_mutex() -> Any:
    """Return a Win32 mutex handle if this is the only running instance, else None."""
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return True
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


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
    smoke_out: Path | str | None = None,
    debug: bool = False,
) -> int:
    configure_logging(debug=debug)
    enable_dpi_awareness()

    mutex_handle = None
    if not smoke_test:
        mutex_handle = _acquire_single_instance_mutex()
        if mutex_handle is None:
            log.info("J.A.R.V.I.S. is already running in the system tray.")
            return 0

    cfg_path = ensure_config_file(config_path if config_path is not None else DEFAULT_CONFIG_PATH)
    cfg: dict[str, Any] = load_config(cfg_path)
    if start_hidden_override:
        cfg.setdefault("window", {})["start_hidden"] = True

    hotkey_mgr: HotkeyManager | None = None
    tray: TrayController | None = None

    def _quit_all() -> None:
        log.info("Shutting down J.A.R.V.I.S....")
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
        smoke_out=smoke_out,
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
            on_toggle_startup=lambda: toggle_startup(cfg_path),
            is_startup_cb=is_startup_enabled,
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
        if isinstance(mutex_handle, int) and sys.platform == "win32":
            try:
                ctypes.WinDLL("kernel32").CloseHandle(mutex_handle)
            except Exception:
                pass

    return 0

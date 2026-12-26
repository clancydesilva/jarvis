"""Pure ctypes Win32 helpers for DPI awareness, positioning, styling, and focus."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
from typing import Any

# DPI awareness constants
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

# SystemParametersInfo constants
SPI_GETWORKAREA = 0x0030

# DWM window attributes
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWCP_ROUND = 2
BORDER_COLOR_SUBTLE_DARK = 0x001E3852  # COLORREF BGR for warm bronze-amber #52381E

# Window style constants
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000

# SetWindowPos constants
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040

# ShowWindow constants
SW_SHOW = 5
SW_RESTORE = 9

# Foreground allowance
ASFW_ANY = 0xFFFFFFFF

# Non-client drag constants
WM_NCLBUTTONDOWN = 0x00A1
HTCAPTION = 2

# Edit control cue banner (placeholder text)
EM_SETCUEBANNER = 0x1501

# SendInput constants
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_MENU_MASK = 0xE8  # Unassigned VK used to suppress Start Menu on Win key release

# Pointer-sized integer type for 32/64-bit safety
LONG_PTR = ctypes.c_ssize_t if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("ki", KEYBDINPUT),
        ("mi", MOUSEINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

    user32.SystemParametersInfoW.argtypes = [
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    user32.SystemParametersInfoW.restype = wintypes.BOOL

    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL

    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL

    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND

    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL

    user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    user32.AllowSetForegroundWindow.restype = wintypes.BOOL

    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL

    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL

    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL

    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL

    user32.ReleaseCapture.argtypes = []
    user32.ReleaseCapture.restype = wintypes.BOOL

    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = LONG_PTR

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT

    if hasattr(user32, "GetWindowLongPtrW"):
        _get_window_long_ptr = user32.GetWindowLongPtrW
        _set_window_long_ptr = user32.SetWindowLongPtrW
    else:
        _get_window_long_ptr = user32.GetWindowLongW
        _set_window_long_ptr = user32.SetWindowLongW

    _get_window_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int]
    _get_window_long_ptr.restype = LONG_PTR
    _set_window_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int, LONG_PTR]
    _set_window_long_ptr.restype = LONG_PTR

    dwmapi.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
else:
    user32 = None
    kernel32 = None
    dwmapi = None


def enable_dpi_awareness() -> None:
    """Enable per-monitor v2 DPI awareness so coordinates match physical pixels."""
    if user32 is None:
        return
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wintypes.BOOL
        if fn(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
            return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def get_system_dpi_scale() -> float:
    """Return system DPI scale factor (e.g. 1.0 for 96 DPI, 2.0 for 192 DPI)."""
    if user32 is None:
        return 1.0
    try:
        fn = user32.GetDpiForSystem
        fn.argtypes = []
        fn.restype = wintypes.UINT
        dpi = fn()
        if dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def get_work_area() -> tuple[int, int, int, int]:
    """Return primary monitor work area (left, top, right, bottom) excluding taskbar."""
    if user32 is None:
        return (0, 0, 1920, 1032)
    rect = RECT()
    ok = user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """Return window rectangle (left, top, right, bottom) in screen pixels."""
    if user32 is None:
        return (0, 0, 0, 0)
    rect = RECT()
    ok = user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def is_window_topmost(hwnd: int) -> bool:
    """Return True if hwnd currently has the WS_EX_TOPMOST extended style."""
    if user32 is None or not hwnd:
        return False
    ex_style = int(_get_window_long_ptr(wintypes.HWND(hwnd), GWL_EXSTYLE))
    return bool(ex_style & WS_EX_TOPMOST)


def compute_popup_rect(
    window_cfg: dict[str, Any],
    work_area: tuple[int, int, int, int] | None = None,
    *,
    height_override: int | None = None,
    dpi_scale: float | None = None,
) -> tuple[int, int, int, int]:
    """Compute (x, y, width, height) in physical pixels for the popup anchored inside work_area."""
    if work_area is None:
        work_area = get_work_area()
    work_left, work_top, work_right, work_bottom = work_area
    avail_w = max(200, work_right - work_left)
    avail_h = max(60, work_bottom - work_top)

    use_scale = bool(window_cfg.get("dpi_scale_dimensions", True))
    scale = float(dpi_scale) if dpi_scale is not None else (get_system_dpi_scale() if use_scale else 1.0)
    if not use_scale and dpi_scale is None:
        scale = 1.0

    def _px(val: Any, default: int) -> int:
        return int(round(float(val if val is not None else default) * scale))

    margin_left = _px(window_cfg.get("margin_left"), 12)
    margin_right = _px(window_cfg.get("margin_right", window_cfg.get("margin_left", 12)), 12)
    margin_bottom = _px(window_cfg.get("margin_bottom"), 12)

    raw_width = _px(window_cfg.get("width"), 480)
    base_height = (
        height_override
        if height_override is not None
        else window_cfg.get("height", window_cfg.get("expanded_height", 460))
    )
    raw_height = _px(base_height, 460)

    width = min(raw_width, max(200, avail_w - margin_left - margin_right))
    height = min(raw_height, max(48, avail_h - margin_bottom * 2))

    anchor = str(window_cfg.get("anchor", "bottom_right")).lower()
    if anchor == "bottom_right":
        x = work_right - width - margin_right
        y = work_bottom - height - margin_bottom
    elif anchor == "bottom_left":
        x = work_left + margin_left
        y = work_bottom - height - margin_bottom
    elif anchor == "bottom_center":
        x = work_left + (avail_w - width) // 2
        y = work_bottom - height - margin_bottom
    elif anchor == "center":
        x = work_left + (avail_w - width) // 2
        y = work_top + (avail_h - height) // 2
    else:
        x = work_right - width - margin_right
        y = work_bottom - height - margin_bottom

    x = max(work_left, min(x, work_right - width))
    y = max(work_top, min(y, work_bottom - height))
    return (int(x), int(y), int(width), int(height))


def apply_window_styles(
    hwnd: int,
    *,
    rounded_corners: bool = True,
    always_on_top: bool = True,
    hide_from_taskbar: bool = True,
    border_color: int | None = BORDER_COLOR_SUBTLE_DARK,
) -> None:
    """Apply dark mode, rounded Windows 11 corners, subtle border, topmost, and tool-window styles."""
    if user32 is None or dwmapi is None or not hwnd:
        return
    h = wintypes.HWND(hwnd)

    # Immersive dark mode
    dark = ctypes.c_int(1)
    dwmapi.DwmSetWindowAttribute(
        h,
        DWMWA_USE_IMMERSIVE_DARK_MODE,
        ctypes.byref(dark),
        ctypes.sizeof(dark),
    )

    # Windows 11 rounded corners
    if rounded_corners:
        corner = ctypes.c_int(DWMWCP_ROUND)
        dwmapi.DwmSetWindowAttribute(
            h,
            DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(corner),
            ctypes.sizeof(corner),
        )

    # Subtle native 1px dark border (Windows 11 22000+)
    if border_color is not None:
        color_val = ctypes.c_uint32(border_color)
        dwmapi.DwmSetWindowAttribute(
            h,
            DWMWA_BORDER_COLOR,
            ctypes.byref(color_val),
            ctypes.sizeof(color_val),
        )

    # Hide from taskbar using WS_EX_TOOLWINDOW
    if hide_from_taskbar:
        ex_style = _get_window_long_ptr(h, GWL_EXSTYLE)
        new_style = (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        _set_window_long_ptr(h, GWL_EXSTYLE, new_style)

    insert_after = wintypes.HWND(HWND_TOPMOST if always_on_top else HWND_NOTOPMOST)
    user32.SetWindowPos(
        h,
        insert_after,
        0,
        0,
        0,
        0,
        SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
    )


def position_window(
    hwnd: int,
    x: int,
    y: int,
    width: int,
    height: int,
    *,
    always_on_top: bool = True,
    activate: bool = False,
) -> None:
    """Move and resize window to exact physical pixel coordinates."""
    if user32 is None or not hwnd:
        return
    insert_after = wintypes.HWND(HWND_TOPMOST if always_on_top else HWND_NOTOPMOST)
    flags = SWP_SHOWWINDOW if activate else SWP_NOACTIVATE
    user32.SetWindowPos(
        wintypes.HWND(hwnd),
        insert_after,
        int(x),
        int(y),
        int(width),
        int(height),
        flags,
    )


def set_textbox_placeholder(hwnd: int, text: str, show_when_focused: bool = True) -> None:
    """Set native Win32 cue banner (placeholder text) on an Edit/TextBox control."""
    if user32 is None or not hwnd:
        return
    buf = ctypes.create_unicode_buffer(text)
    user32.SendMessageW(
        wintypes.HWND(hwnd),
        EM_SETCUEBANNER,
        1 if show_when_focused else 0,
        ctypes.cast(buf, ctypes.c_void_p).value or 0,
    )


def get_foreground_hwnd() -> int:
    """Return current foreground window handle, or 0."""
    if user32 is None:
        return 0
    return int(user32.GetForegroundWindow() or 0)


def force_foreground(hwnd: int, *, always_on_top: bool = True) -> None:
    """Reliably bring hwnd above all open windows without desyncing modifier keys."""
    if user32 is None or kernel32 is None or not hwnd:
        return
    h = wintypes.HWND(hwnd)
    if user32.IsIconic(h):
        user32.ShowWindow(h, SW_RESTORE)
    else:
        user32.ShowWindow(h, SW_SHOW)

    # Re-assert topmost Z-order first so it cannot get stuck underneath other windows
    insert_after = wintypes.HWND(HWND_TOPMOST if always_on_top else HWND_NOTOPMOST)
    user32.SetWindowPos(
        h,
        insert_after,
        0,
        0,
        0,
        0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW,
    )

    try:
        user32.AllowSetForegroundWindow(ASFW_ANY)
    except Exception:
        pass

    user32.BringWindowToTop(h)
    user32.SetForegroundWindow(h)

    # Only use AttachThreadInput as a fallback if Windows refused foreground activation
    if int(user32.GetForegroundWindow() or 0) == hwnd:
        return

    fg_hwnd = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
    attached = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        user32.BringWindowToTop(h)
        user32.SetForegroundWindow(h)
    finally:
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)


def send_menu_mask_key() -> None:
    """Send an unassigned key tap to prevent Start Menu from opening on Win keyup."""
    if user32 is None:
        return
    inputs = (INPUT * 2)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].union.ki.wVk = VK_MENU_MASK
    inputs[0].union.ki.dwFlags = 0

    inputs[1].type = INPUT_KEYBOARD
    inputs[1].union.ki.wVk = VK_MENU_MASK
    inputs[1].union.ki.dwFlags = KEYEVENTF_KEYUP

    user32.SendInput(2, inputs, ctypes.sizeof(INPUT))


def begin_window_drag(hwnd: int) -> None:
    """Initiate native window dragging from a custom title bar."""
    if user32 is None or not hwnd:
        return
    user32.ReleaseCapture()
    user32.SendMessageW(wintypes.HWND(hwnd), WM_NCLBUTTONDOWN, HTCAPTION, 0)

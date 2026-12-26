# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for J.A.R.V.I.S. standalone Windows bundle (onedir)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / "ui" / "jarvis_popup.html"), "ui"),
    (str(ROOT / "config.example.json"), "."),
    (str(ROOT / "assets" / "jarvis.ico"), "assets"),
]
binaries = []
hiddenimports = [
    "clr",
    "pythonnet",
    "clr_loader",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "pystray._win32",
    "PIL._tkinter_finder",
]

for pkg in ("webview", "pythonnet", "clr_loader", "pystray", "google.antigravity"):
    p_datas, p_bins, p_hidden = collect_all(pkg)
    datas += p_datas
    binaries += p_bins
    hiddenimports += p_hidden

hiddenimports += collect_submodules("jarvis")

a = Analysis(
    [str(ROOT / "run_jarvis.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=list(dict.fromkeys(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "scipy"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Jarvis",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "jarvis.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Jarvis",
)

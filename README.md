# J.A.R.V.I.S. — Custom AI Quick-View Pop-Up for Windows

A lightweight, Windows 11 system-tray AI assistant styled after the *Age of Ultron* amber/gold HUD. It repurposes your laptop's physical **Copilot key** (`VK_F23`) — or **`Ctrl + Alt + G`** — into a fast, always-on-top Quick-View overlay anchored **bottom-right above your taskbar**.

### Highlights
- **Two-state minimalist HUD:** Compact prompt bar (`480 × 64` DIPs) that smoothly expands upward into a full streaming chat panel (`480 × 460` DIPs).
- **Press vs. Hold hotkey:** Tap for a compact new prompt; hold (~300 ms) for an expanded chat; tap/hold while a prompt is running in the background to jump straight back into it.
- **Multi-provider BYOK (Bring Your Own Key):** Built-in streaming support for **Google Gemini**, **Anthropic Claude**, **DeepSeek**, **OpenAI**, **OpenRouter**, **Ollama** (free & local), or any OpenAI-compatible endpoint.
- **Antigravity Agent mode:** Toggle **Agent** in the header to read/search files, edit code, and run commands with collapsible tool pills, inline **Allow / Deny** approvals, and persistent per-chat session memory.
- **Local & private:** Your API keys, settings (`config.json`), and chat history (`data/chats.json`) stay strictly on your PC.
- **Optional Web mode:** Switch `"mode": "web"` in `config.json` to embed `gemini.google.com` directly using your Google AI Pro browser session.

---

## Installation

### Option 1: Windows Installer / Portable EXE (Recommended)
Download the latest release from [GitHub Releases](https://github.com/clancydesilva/jarvis/releases):

- **Installer:** `Jarvis-Setup-1.0.2.exe` — per-user Windows installer (no Admin prompt needed), optional Start-on-Boot & Desktop shortcut, automatic upgrade close (`CloseApplications=yes`), full uninstaller.
- **Portable:** `Jarvis-1.0.2-windows-x64-portable.zip` — extract anywhere and run `Jarvis.exe`.

> **Where your config & chats live:**
> - **Packaged EXE / Installer:** `%LOCALAPPDATA%\Jarvis\config.json` and `%LOCALAPPDATA%\Jarvis\data\` *(open anytime via the system tray icon → **Open config.json**)*.
> - **Running from source:** `config.json` and `data/` inside the repository folder.

### Option 2: Run from Source
```powershell
git clone https://github.com/clancydesilva/jarvis.git
cd jarvis
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
Copy-Item config.example.json config.json
.\start_jarvis.bat
```
*(Use `start_jarvis_silent.vbs` to launch silently in the background system tray with no console window.)*

---

## How to Get API Keys

You only need a key for the provider(s) you plan to use.

| Provider | Where to Get a Key | Notes |
| --- | --- | --- |
| **Google Gemini** *(default)* | [Google AI Studio → API Keys](https://aistudio.google.com/apikey) | Sign in with Google → **Create API key**. Free tier available. *(Note: a Google AI Pro web subscription is separate from Gemini API keys — to use your Pro web subscription instead, see [Web Mode](#g-switching-between-api-mode--web-mode).)* |
| **Anthropic Claude** | [Anthropic Console → API Keys](https://console.anthropic.com/settings/keys) | Sign in → **API Keys** → **Create Key**. Works in direct chat mode. |
| **DeepSeek** | [DeepSeek Platform → API Keys](https://platform.deepseek.com/api_keys) | Sign in → **API keys** → **Create new API key**. |
| **OpenAI** | [OpenAI Platform → API Keys](https://platform.openai.com/api-keys) | Sign in → **Create new secret key**. |
| **OpenRouter** | [OpenRouter → Keys](https://openrouter.ai/keys) | One key for 100+ models (Claude, GPT, DeepSeek, Llama, etc.). |
| **Ollama** *(free & local)* | [ollama.com](https://ollama.com) | **No API key required.** Install Ollama, run `ollama pull llama3.2` (or `qwen2.5-coder`), make sure it's running at `http://localhost:11434/v1`, and select **Ollama** in Settings. |

### 3 Ways to Add Your Key

1. **In-App Settings (`⚙`)** *(easiest)*:
   - Open Jarvis, expand the panel, and click the gear icon **`⚙`**.
   - Choose your **Provider**, paste your **API Key**, optionally adjust **Base URL** / **Model**, and click **Save**.
2. **Environment Variables** *(optional — great if you already export keys)*:
   - `GEMINI_API_KEY`
   - `ANTHROPIC_API_KEY`
   - `DEEPSEEK_API_KEY`
   - `OPENAI_API_KEY`
   - `OPENROUTER_API_KEY`
3. **Edit `config.json` directly**:
   - Right-click the amber J.A.R.V.I.S. tray icon → **Open config.json** (or edit `config.json` in the repo root if running from source).
   - Paste your key under `providers.<provider>.api_key` (or `api.gemini_api_key` for Gemini).

---

## How the Pop-Up & Hotkey Work

### Press vs. Hold Trigger (`trigger_mode: "press_and_hold"`)
- **Short tap (idle):** Opens the **compact prompt bar** (`480 × 64` DIPs) with a fresh new chat.
- **Hold ~300 ms (idle):** Opens the **expanded chat panel** (`480 × 460` DIPs) with a fresh new chat.
- **Tap or hold while a prompt is running** *(or finished while hidden)*: Reopens **expanded** straight back into that active chat.
- **Tap while visible:** Hides Jarvis. **`Esc`** also hides it. Click the **Pin** icon to prevent auto-hiding when you click outside.
- **Backup hotkey:** **`Ctrl + Alt + G`** works anytime alongside the Copilot key.

### Antigravity Agent Mode
Toggle the **Agent** pill in the expanded header to hand prompts to the official `google-antigravity` Python SDK for real PC and file control:
- Streams replies with a collapsible **tool-call accordion** (`⚙ list_directory: ...`).
- Supports **Gemini** directly and **OpenAI-compatible** endpoints (e.g. Ollama / LM Studio). Turn **Agent** off for direct chat with native **Claude**, Gemini, DeepSeek, OpenAI, OpenRouter, or Ollama.
- Conversations persist per chat in `data/chats.json` (with backing trajectories in `data/antigravity_sessions/`) and automatically resume when reopened from **History (`☰`)**.

**Autonomy levels** (configured in **`⚙` → Permissions** — all levels have full tool access; this only controls what runs without asking):
- **`ask`** — **Auto-read, ask to edit/run (Recommended):** Reads and searches files automatically; shows inline **Allow / Deny** buttons before creating/editing files or running shell commands.
- **`ask_all`** — **Ask for everything:** Prompts **Allow / Deny** before every tool call.
- **`allow_all`** — **Allow all (no prompts):** Runs autonomously without confirmation prompts *(still honors `deny_patterns`)*.

*(Legacy `"read_only"` entries in older `config.json` files automatically normalize to `"ask"`.)*

---

## Customization Guide

All runtime settings live in `config.json` (see [config.example.json](config.example.json) for the full template). Changes to `config.json` take effect the next time you restart Jarvis unless changed inside **`⚙` Settings**.

### A. Switching Providers, Adding Models, or Custom OpenAI-Compatible Endpoints
You can use **any** OpenAI-compatible server (LM Studio, Groq, Together AI, vLLM, etc.) by entering its `Base URL` and `Model` in **`⚙` Settings** — or by adding a block under `providers` in `config.json`:

```json
"providers": {
  "active": "groq",
  "groq": {
    "type": "openai_compatible",
    "base_url": "https://api.groq.com/openai/v1",
    "api_key": "YOUR_GROQ_API_KEY_HERE",
    "model": "llama-3.3-70b-versatile",
    "models": [
      "llama-3.3-70b-versatile",
      "mixtral-8x7b-32768"
    ]
  }
}
```
To add more models to an existing provider's dropdown, append them to its `"models"` array.

### B. Customizing the System Prompt / Persona
Edit `api.system_prompt` in `config.json` to change how Jarvis responds:
```json
"api": {
  "system_prompt": "You are J.A.R.V.I.S., Tony Stark's concise, polite British AI assistant. Keep answers brief and direct."
}
```

### C. Customizing Agent Workspace & Safety Rules (`deny_patterns`)
Restrict the default folder Agent starts in and block dangerous command/file patterns (Deny rules always override Ask and Allow):
```json
"agent": {
  "enabled": true,
  "workspace_dir": "C:\\Users\\YourName\\Projects",
  "permission_mode": "ask",
  "deny_patterns": [
    "run_command(rm -rf *)",
    "run_command(Remove-Item *-Recurse*-Force*)",
    "edit_file(C:\\Windows\\*)"
  ]
}
```
Leave `"workspace_dir": ""` to default to your Windows user folder.

### D. Customizing Hotkeys & Trigger Mode
Adjust how your Copilot key or fallback shortcut behaves:
```json
"hotkey": {
  "trigger_mode": "press_and_hold",
  "hold_threshold_ms": 300,
  "copilot_key": {
    "enabled": true,
    "modifiers": null,
    "vk_code": 134,
    "vk_name": "VK_F23",
    "scan_code": null,
    "suppress_os_default": true
  },
  "fallback_hotkey": {
    "enabled": true,
    "modifiers": ["ctrl", "alt"],
    "vk_code": 71,
    "vk_name": "G",
    "suppress_os_default": true
  }
}
```
- `trigger_mode`: `"press_and_hold"` (default), `"tap"` (always compact on press), or `"hold"` (only trigger when held).
- `hold_threshold_ms`: How long to hold before opening expanded (default `300` ms).
- **Different laptop key?** Run `.\test_copilot_key.bat` (from source) to inspect the exact `vk_code`, `scan_code`, and `modifiers` your physical key sends.
- **Change fallback hotkey:** Replace `modifiers` (e.g. `["ctrl", "shift"]`) and `vk_code` (ASCII/Windows virtual-key code, e.g. `71` = `G`, `74` = `J`, `32` = `Space`).

### E. Customizing Window Position, Size & Behavior
```json
"window": {
  "anchor": "bottom_right",
  "width": 480,
  "compact_height": 64,
  "expanded_height": 460,
  "margin_left": 12,
  "margin_right": 12,
  "margin_bottom": 12,
  "dpi_scale_dimensions": true,
  "start_compact": true,
  "animate_expand": true,
  "always_on_top": true,
  "auto_hide_on_blur": true,
  "hide_on_escape": true,
  "start_hidden": false,
  "rounded_corners": true
}
```
- `anchor`: `"bottom_right"`, `"bottom_left"`, `"bottom_center"`, or `"center"`.
- Dimensions are logical DIPs and scale automatically with Windows display scaling when `dpi_scale_dimensions` is `true`.

### F. Customizing UI Colors & Theme *(From Source)*
All colors are defined as CSS custom properties in the `:root` block at the top of [ui/jarvis_popup.html](ui/jarvis_popup.html):
```css
:root {
  --bg: #12100e;
  --bg-elevated: #1b1714;
  --bg-hover: #28211b;
  --bg-active: #352b22;
  --border: #33271d;
  --border-strong: #4a3727;
  --text: #f5efe8;
  --text-muted: #ae9e8e;
  --accent: #ff8c1a;        /* Age of Ultron amber */
  --accent-hover: #ffb347;
  --accent-gold: #ffd180;
  --accent-soft: rgba(255, 140, 26, 0.15);
  --accent-glow: rgba(255, 140, 26, 0.35);
}
```
For example, swap `--accent` to `#38bdf8` (and matching RGB `56, 189, 248`) for a classic Iron Man arc-reactor cyan theme.

### G. Switching Between API Mode & Web Mode
Prefer using your **Google AI Pro** web subscription directly instead of an API key? Change one line in `config.json` and restart Jarvis:
```json
"mode": "web"
```
This embeds `https://gemini.google.com/app` in the same floating popup with a persistent WebView2 profile (`data/webview2_profile`). Switch back to `"mode": "api"` anytime.

### H. Run on Windows Startup
- **Easiest:** Right-click the J.A.R.V.I.S. system tray icon → check **Run on Windows Startup**.
- **CLI (from source):**
  ```powershell
  .\.venv\Scripts\python.exe tools\startup.py enable
  .\.venv\Scripts\python.exe tools\startup.py status
  .\.venv\Scripts\python.exe tools\startup.py disable
  ```

---

## Configuration Reference (`config.json`)

| Key | Default | Description |
| --- | --- | --- |
| `mode` | `"api"` | `"api"` uses the custom HUD + BYOK streaming / Agent mode; `"web"` embeds `gemini.google.com`. |
| `api.gemini_api_key` | `"YOUR_GEMINI_API_KEY_HERE"` | Legacy/fallback Gemini API key (or set `GEMINI_API_KEY` env var). |
| `api.model` | `"gemini-3.5-flash-lite"` | Default Gemini model in the dropdown. |
| `api.chats_file` | `"data/chats.json"` | Local file storing chat history and per-chat Agent session IDs. |
| `api.system_prompt` | `"You are Jarvis, ..."` | System prompt / persona sent to chat & Agent sessions. |
| `providers.active` | `"gemini"` | Active provider ID (`gemini`, `claude`, `deepseek`, `openai`, `openrouter`, `ollama`, or custom). |
| `agent.enabled` | `false` | Initial state of the **Agent** toggle pill. |
| `agent.workspace_dir` | `""` | Default working directory for Agent (`""` = user home directory). |
| `agent.permission_mode` | `"ask"` | Autonomy level: `"ask"`, `"ask_all"`, or `"allow_all"`. |
| `agent.deny_patterns` | `["run_command(rm -rf *)", ...]` | Tool patterns always blocked regardless of permission mode. |
| `hotkey.trigger_mode` | `"press_and_hold"` | `"press_and_hold"`, `"tap"`, or `"hold"`. |
| `hotkey.hold_threshold_ms` | `300` | Hold duration (ms) to open expanded in `press_and_hold` / `hold` modes. |
| `hotkey.copilot_key` | `VK_F23` (`vk_code: 134`) | Primary physical hotkey; `modifiers`/`scan_code: null` matches across laptop firmware variants. |
| `hotkey.fallback_hotkey` | `Ctrl + Alt + G` | Backup global toggle hotkey. |
| `window.anchor` | `"bottom_right"` | Screen corner/position (`bottom_right`, `bottom_left`, `bottom_center`, `center`). |
| `window.always_on_top` | `true` | Keeps Jarvis floating above other windows. |
| `window.auto_hide_on_blur` | `true` | Hides when clicking outside (paused when pinned). |

---

## Tests & Building Locally

```powershell
# Run unit tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Live GUI smoke test (uses an isolated temp profile)
.\.venv\Scripts\python.exe run_jarvis.py --smoke-test

# Inspect your laptop's Copilot key codes
.\test_copilot_key.bat

# Build standalone EXE + Inno Setup 6 installer
.\.venv\Scripts\python.exe packaging\generate_icon.py
.\.venv\Scripts\python.exe -m PyInstaller packaging\jarvis.spec --noconfirm --clean
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\jarvis_installer.iss
```

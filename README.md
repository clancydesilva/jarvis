# Jarvis — Custom Gemini Quick-View Pop-Up for Windows

A minimalist, Windows 11 system-tray assistant that repurposes your laptop's **Copilot key** (`VK_F23`) into a **100% custom Copilot Quick-View overlay** anchored **bottom-right directly above your taskbar**.

By default it runs in **`api` mode** using a single unified HTML/CSS/JS interface ([ui/jarvis_popup.html](ui/jarvis_popup.html)) powered by the **streaming Gemini API** (`streamGenerateContent?alt=sse`) and persistent local chat history (`data/chats.json`). You can also switch back to `"mode": "web"` in `config.json` anytime to embed `gemini.google.com` with Google AI Pro.

---

## How It Works

1. **Red Box — Compact Prompt Bar (`480 × 64` DIPs, auto-scaled for DPI):**
   - Opens on your **Copilot key** (`VK_F23`) or **`Ctrl + Alt + G`**, floating **always-on-top** above open windows at the bottom-right above the taskbar.
   - Features a draggable `✦` sparkle, **History (`☰`)**, auto-focused input (`Ask Gemini anything...`), circular blue **Send (`→`)**, **Expand (`⤢`)**, and **Exit (`✕`)**.
2. **Green Box — Expanded Custom Chat (`480 × 460` DIPs):**
   - Smoothly expands **upward** from the same bottom-right anchor when you press **Enter**, click **→**, **☰**, or **⤢**.
   - **Token-by-token streaming replies** with safe Markdown rendering (headings, bold/italic, lists, blockquotes, inline code, fenced code blocks with **Copy**, external links).
   - **Stop (`■`)** button while generating, model selector (`gemini-2.5-flash`, `gemini-2.5-pro`, `gemini-2.0-flash`), **Pin**, **New Chat (`+`)**, **Collapse (`—`)**, and **Exit (`✕`)**.
   - **Slide-over Chat History drawer (`☰`)** saved locally in `data/chats.json` — click any conversation to reload and continue chatting, or delete old chats.

---

## Quick Start & API Key Setup

1. Launch Jarvis (close any previously running instance first):
   ```powershell
   .\start_jarvis.bat
   ```
   *(Or double-click `start_jarvis_silent.vbs` to run silently in the background tray.)*
2. **Add your Gemini API key** in either of two ways:
   - **In-app:** Paste your key from Google AI Studio right into the setup card (or click the **gear icon `⚙`**) and press **Save Key** — it writes straight to `config.json`.
   - **Manually:** Copy `config.example.json` to `config.json` (gitignored so secrets stay local), replace `"YOUR_GEMINI_API_KEY_HERE"` (`api.gemini_api_key`), or set the `GEMINI_API_KEY` environment variable.

*(Want to use your Google AI Pro web session instead? Change `"mode"` to `"web"` in `config.json`.)*

---

## Configuration (`config.json`)

| Setting | Default | Description |
| --- | --- | --- |
| `mode` | `"api"` | `"api"` uses the custom Quick-View UI + Gemini API; `"web"` embeds `gemini.google.com`. |
| `api.gemini_api_key` | `"YOUR_GEMINI_API_KEY_HERE"` | Gemini API key (or use `GEMINI_API_KEY` env var). |
| `api.model` | `"gemini-2.5-flash"` | Default model selected in the header dropdown. |
| `api.models` | `["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"]` | Models shown in the dropdown. |
| `api.chats_file` | `"data/chats.json"` | Local file storing saved chat history. |
| `hotkey.copilot_key` | `VK_F23` (`vk_code: 134`, `modifiers: null`, `scan_code: null`) | Primary trigger; matches `VK_F23` regardless of firmware modifiers/scan code. |
| `hotkey.fallback_hotkey` | `Ctrl + Alt + G` | Backup global toggle hotkey. |
| `window.anchor` | `"bottom_right"` | Also supports `"bottom_left"`, `"bottom_center"`, `"center"`. |
| `window.width` / `compact_height` / `expanded_height` | `480` / `64` / `460` | Logical DIPs, auto-scaled for high-DPI displays (`dpi_scale_dimensions: true`). |
| `window.always_on_top` | `true` | Keeps Jarvis above open windows on every open/expand. |
| `window.auto_hide_on_blur` | `true` | Hides when clicking outside (paused when pinned). |

---

## Tests & Utilities

```powershell
# Unit tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Live GUI smoke test (uses an isolated temp profile)
.\.venv\Scripts\python.exe run_jarvis.py --smoke-test

# Inspect Copilot key
.\test_copilot_key.bat

# Windows Startup toggle
.\.venv\Scripts\python.exe tools\startup.py enable
.\.venv\Scripts\python.exe tools\startup.py status
.\.venv\Scripts\python.exe tools\startup.py disable
```

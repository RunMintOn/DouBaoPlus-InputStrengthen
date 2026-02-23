# DoubaoPlus (Windows MVP)

DoubaoPlus is a desktop helper that enhances Doubao speech input with a second-pass LLM rewrite.

## What it does

- Reads transcript text from the Doubao voice panel via UI Automation.
- Hotkey trigger by default: `Shift+Enter` (does not hijack plain Enter).
- Optional keyword trigger mode (default keyword: `括号优化`) with near-tail fallback.
- Waits for short silence before keyword evaluation (default: 700ms).
- Shows **only optimized text** in a docked preview window.
- After model returns, supports `Enter` to inject optimized text back to the target input.
- Supports one-click copy and clipboard fallback when injection fails.

## What it does not do (v1)

- No automatic second Enter send (it only pastes text, does not auto-send message).
- No original-text mirror mode.

## Setup (Windows)

1. Install Python 3.11+ on Windows.
2. Create and activate virtual environment:

```bash
python -m venv .venv
.venv\Scripts\activate
```

3. Install runtime dependencies:

```bash
pip install -r requirements.txt
```

4. Run app:

```bash
python main.py
```

5. Open `Settings` in the app and configure:
- API Base URL (OpenAI-compatible)
- API Key
- Fetch Models (recommended for relay providers) or input Model manually
- Timeout
- Enable hotkey trigger + hotkey string
- Enable keyword trigger
- Trigger keyword
- Silence trigger (advanced)
- Keyword tail window (advanced)
- Reader poll interval (advanced)
- Debug window detection (advanced)
- Auto close Doubao overlay after inject
- Allow global ESC fallback (unsafe, advanced)
- System Prompt (advanced, customizable)
- Request logs (phase + latency + message)
- Debug Request panel for manual send/receive verification

## Development checks

Install development dependencies:

```bash
pip install -r requirements-dev.txt
```

Run all checks:

```bash
powershell -ExecutionPolicy Bypass -File .\scripts\dev_check.ps1
```

Run checks without tests:

```bash
powershell -ExecutionPolicy Bypass -File .\scripts\dev_check.ps1 -SkipTests
```

## Recommended flow

1. Focus an input box and open Doubao voice input.
2. Speak your content.
3. Trigger optimization:
   - Press `Shift+Enter` (default), or
   - Enable keyword trigger and end with keyword (e.g. `括号优化`).
4. DoubaoPlus calls LLM and updates the right-side preview.
5. Press `Enter` to inject optimized text back to your input box, or click `Copy`.

## Troubleshooting

- If status is `Waiting for Doubao voice window`, ensure the Doubao voice panel is opened by hotkey.
- If status is `LLM not configured`, open `Settings` and set API Base URL / Key / Model.
- If API test fails, verify Base URL / Key / Model in Settings.
- If preview window is out of place, reduce display scaling or adjust preview size in `.env`.
- If PowerShell prints `output doesn't support virtual terminal`, this is a shell profile warning and does not affect this project.

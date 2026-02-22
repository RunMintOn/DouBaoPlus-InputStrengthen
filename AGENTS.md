# Repository Guidelines

## Project Structure & Module Organization
- Entry point: `main.py` (starts `DoubaoPlusApp`).
- Core code: `src/doubaoplus/`
  - `app.py`: main Tkinter app shell.
  - `controller.py`: polling loop, trigger flow, optimization orchestration.
  - `doubao_reader.py`: UI Automation window/text discovery.
  - `preview_window.py`: docked floating preview UI.
  - `settings_window.py`, `env_store.py`, `llm_client.py`, `trigger.py`: settings, persistence, API, keyword logic.
- Config template: `.env.example`.
- Docs: `README.md`.
- Assets/screenshots: `image.png`, `image copy.png` (not runtime dependencies).

## Build, Test, and Development Commands
- Install deps:
  - `pip install -r requirements.txt`
- Run app:
  - `python main.py`
- Quick syntax check:
  - `python -m compileall main.py src`

Note: UI Automation (`uiautomation`, `pywin32`) requires Windows runtime. Editing in WSL is fine, but run the app/tests with Windows Python.

## Coding Style & Naming Conventions
- Language: Python 3.11+ with type hints.
- Indentation: 4 spaces, no tabs.
- Naming:
  - modules/files: `snake_case.py`
  - classes: `PascalCase`
  - functions/variables: `snake_case`
  - constants: `UPPER_SNAKE_CASE`
- Prefer small, single-purpose methods and explicit status messages for UI state changes.
- Keep UI strings user-facing and concise.

## Testing Guidelines
- Current status: no dedicated `tests/` suite yet.
- For now, run smoke checks:
  1. Launch app (`python main.py`)
  2. Open Settings and test API connection
  3. Verify keyword trigger and preview copy flow
- When adding tests, use `pytest` with files named `tests/test_*.py`.
- Prioritize unit tests for `trigger.py`, `env_store.py`, and text extraction heuristics.

## Commit & Pull Request Guidelines
- Repository currently has no commit history; use Conventional Commits going forward:
  - `feat: ...`, `fix: ...`, `docs: ...`, `refactor: ...`, `test: ...`
- Keep commits focused and atomic.
- PRs should include:
  - summary of behavior changes
  - verification steps (commands + manual checks)
  - screenshots/GIFs for UI changes
  - linked issue/task when applicable

## Security & Configuration Tips
- Never commit real API keys or `.env`.
- Store credentials via Settings (written to local `.env`) and keep `.env.example` sanitized.
- Validate API base URL/model before release to avoid accidental provider lock-in.

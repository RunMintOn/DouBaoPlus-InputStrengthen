from __future__ import annotations

import src.doubaoplus.controller as controller_mod
from src.doubaoplus.config import AppSettings
from src.doubaoplus.doubao_reader import DoubaoSnapshot, Rect


class _FakeRoot:
    def __init__(self) -> None:
        self.after_calls = []

    def after(self, delay, callback):
        self.after_calls.append((delay, callback))
        return "after-id"

    def after_cancel(self, after_id):
        return None

    def clipboard_clear(self):
        return None

    def clipboard_append(self, _text):
        return None

    def winfo_screenwidth(self):
        return 2560

    def winfo_screenheight(self):
        return 1440


class _FakePreview:
    def __init__(self, root, width, height, gap) -> None:
        self.statuses: list[str] = []
        self.visible = False

    def update_dimensions(self, width, height, gap) -> None:
        return None

    def set_status(self, text: str) -> None:
        self.statuses.append(text)

    def set_result(self, text: str) -> None:
        return None

    def clear_result(self) -> None:
        return None

    def copy_text(self) -> None:
        return None

    def attach_to(self, rect: Rect) -> None:
        return None

    def show(self) -> None:
        self.visible = True

    def hide(self) -> None:
        self.visible = False


def test_trigger_shows_config_message_when_api_missing(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)

    statuses: list[str] = []
    root = _FakeRoot()
    settings = AppSettings(api_key="")
    controller = controller_mod.AppController(root=root, settings=settings, status_cb=statuses.append)

    sample_text = "今天记录一个想法 括号优化"
    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text=sample_text,
        rect=Rect(1200, 1100, 2250, 1320),
    )
    controller._last_text = sample_text
    controller._stable_ticks = controller._settings.stable_ticks
    controller._handled_for_current_text = False

    controller._poll_once()

    assert controller._optimizing is False
    assert statuses[-1] == "LLM not configured"
    assert "LLM not configured. Open Settings first." in controller._preview.statuses

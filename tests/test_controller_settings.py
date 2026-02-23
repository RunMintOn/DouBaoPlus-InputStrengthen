from __future__ import annotations

import src.doubaoplus.controller as controller_mod
from src.doubaoplus.config import AppSettings
from src.doubaoplus.llm_client import DebugSendResult


class _FakeRoot:
    def after(self, delay, callback):
        return "after-id"

    def after_cancel(self, after_id):
        return None

    def clipboard_clear(self):
        return None

    def clipboard_append(self, _text):
        return None

    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080


class _FakePreview:
    def __init__(self, root, width, height, gap) -> None:
        return None

    def update_dimensions(self, width, height, gap) -> None:
        return None

    def set_phase(self, phase) -> None:
        return None

    def set_status(self, text: str) -> None:
        return None

    def set_result(self, text: str) -> None:
        return None

    def attach_to(self, rect) -> None:
        return None

    def show(self) -> None:
        return None

    def hide(self) -> None:
        return None


def test_fetch_models_success(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)

    class _FakeClient:
        def list_models(self):
            return True, ["m1", "m2"]

    monkeypatch.setattr(
        controller_mod.AppController,
        "_make_client",
        staticmethod(lambda settings: _FakeClient()),
    )

    controller = controller_mod.AppController(_FakeRoot(), AppSettings(), status_cb=lambda _msg: None)
    ok, payload = controller.fetch_models(AppSettings())
    assert ok is True
    assert payload == ["m1", "m2"]


def test_fetch_models_failure(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)

    class _FakeClient:
        def list_models(self):
            return False, "HTTP 401"

    monkeypatch.setattr(
        controller_mod.AppController,
        "_make_client",
        staticmethod(lambda settings: _FakeClient()),
    )

    controller = controller_mod.AppController(_FakeRoot(), AppSettings(), status_cb=lambda _msg: None)
    ok, payload = controller.fetch_models(AppSettings())
    assert ok is False
    assert payload == "HTTP 401"


def test_debug_send_once_writes_logs(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)

    class _FakeClient:
        def debug_send_once(self, text: str):
            return DebugSendResult(
                ok=True,
                request_url="https://example.com/v1/chat/completions",
                request_model="m1",
                request_text_preview=text,
                response_text="ok",
                raw_response_preview='{"ok": true}',
                error_message=None,
                latency_ms=123,
                http_status=200,
            )

    monkeypatch.setattr(
        controller_mod.AppController,
        "_make_client",
        staticmethod(lambda settings: _FakeClient()),
    )

    controller = controller_mod.AppController(_FakeRoot(), AppSettings(), status_cb=lambda _msg: None)
    result = controller.debug_send_once(AppSettings(model="debug-model"), "manual debug text")

    logs = controller.get_request_logs()
    assert result.ok is True
    assert len(logs) >= 2
    assert logs[-2].message == "DEBUG send started"
    assert "DEBUG ok" in logs[-1].message


def test_get_locked_target_summary(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(_FakeRoot(), AppSettings(), status_cb=lambda _msg: None)

    controller._remembered_target_hwnd = 456
    controller._remembered_target_updated_ms = 0.0
    controller._remembered_target_title = "VSCode"
    controller._remembered_target_process_name = "Code.exe"

    monkeypatch.setattr(controller_mod, "_win_is_window", lambda _hwnd: True)
    monkeypatch.setattr(controller_mod, "_win_get_window_title", lambda _hwnd: "VSCode")
    monkeypatch.setattr(controller_mod, "_win_get_process_id", lambda _hwnd: 1234)
    monkeypatch.setattr(controller_mod, "_win_get_process_name", lambda _pid: "Code.exe")

    summary = controller.get_locked_target_summary()
    assert "Locked target:" in summary
    assert "Code.exe(1234)" in summary

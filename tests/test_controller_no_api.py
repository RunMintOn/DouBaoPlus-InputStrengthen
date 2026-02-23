from __future__ import annotations

import time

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
        self.phases: list[str] = []
        self.visible = False

    def update_dimensions(self, width, height, gap) -> None:
        return None

    def set_phase(self, phase) -> None:
        self.phases.append(str(getattr(phase, "value", phase)))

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
    settings = AppSettings(api_key="", enable_keyword_trigger=True)
    controller = controller_mod.AppController(root=root, settings=settings, status_cb=statuses.append)

    sample_text = "今天记录一个想法 括号优化"
    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text=sample_text,
        rect=Rect(1200, 1100, 2250, 1320),
    )
    controller._last_text = sample_text
    controller._last_text_change_ms = time.monotonic() * 1000 - (controller._settings.silence_ms + 50)
    controller._pending_keyword_eval = True

    controller._poll_once()

    assert controller._optimizing is False
    assert statuses[-1] == "LLM not configured"
    assert "LLM not configured. Open Settings first." in controller._preview.statuses


def test_global_rate_limit_adds_log(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)

    statuses: list[str] = []
    settings = AppSettings(api_key="x", trigger_keyword="括号优化", enable_keyword_trigger=True)
    controller = controller_mod.AppController(root=_FakeRoot(), settings=settings, status_cb=statuses.append)

    class _ConfiguredClient:
        configured = True

    controller._client = _ConfiguredClient()
    sample_text = "今天总结一下这段内容 括号优化"
    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text=sample_text,
        rect=Rect(1200, 1100, 2250, 1320),
    )
    controller._last_text = sample_text
    controller._last_text_change_ms = time.monotonic() * 1000 - (controller._settings.silence_ms + 50)
    controller._pending_keyword_eval = True
    controller._last_request_ms = time.monotonic() * 1000

    controller._poll_once()

    logs = controller.get_request_logs()
    assert statuses[-1] == "Rate limited"
    assert logs
    assert logs[-1].phase == controller_mod.RequestPhase.RATE_LIMITED
    assert "Global cooldown" in logs[-1].message


def test_text_stream_waits_for_silence(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(api_key="x", silence_ms=800, enable_keyword_trigger=True),
        status_cb=lambda _m: None,
    )

    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text="这是一段还在变化的文本",
        rect=Rect(1200, 1100, 2250, 1320),
    )
    controller._last_text = "这是一段还在变化的文本"
    controller._last_text_change_ms = time.monotonic() * 1000
    controller._pending_keyword_eval = True

    controller._poll_once()

    assert "Waiting for sentence end..." in controller._preview.statuses
    assert controller.get_request_logs() == []


def test_request_logs_can_clear(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(root=_FakeRoot(), settings=AppSettings(), status_cb=lambda _m: None)

    controller._append_request_log(
        phase=controller_mod.RequestPhase.SENT,
        text="hello",
        message="sent",
        latency_ms=None,
    )
    assert controller.get_request_logs()

    controller.clear_request_logs()

    assert controller.get_request_logs() == []


def test_session_log_finalized_on_window_closed(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(root=_FakeRoot(), settings=AppSettings(), status_cb=lambda _m: None)

    full_text = "我现在测试一下这个工具，然后关闭窗口结束本次会话。"
    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text=full_text,
        rect=Rect(1200, 1100, 2250, 1320),
    )
    controller._poll_once()

    controller._latest_snapshot = DoubaoSnapshot(
        window_found=False,
        window_visible=False,
        text="",
        rect=None,
    )
    controller._poll_once()

    logs = controller.get_session_logs()
    assert len(logs) == 1
    assert logs[0].full_text == full_text
    assert logs[0].final_reason == "window_closed"
    assert logs[0].keyword_detected is False


def test_session_log_finalized_on_stop(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(root=_FakeRoot(), settings=AppSettings(), status_cb=lambda _m: None)

    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text="停止前保留会话文本",
        rect=Rect(1200, 1100, 2250, 1320),
    )
    controller._poll_once()
    controller._running = True

    controller.stop()

    logs = controller.get_session_logs()
    assert len(logs) == 1
    assert logs[0].full_text == "停止前保留会话文本"
    assert logs[0].final_reason == "app_stopped"


def test_session_logs_can_clear(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(root=_FakeRoot(), settings=AppSettings(), status_cb=lambda _m: None)

    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text="session to clear",
        rect=Rect(1200, 1100, 2250, 1320),
    )
    controller._poll_once()
    controller._latest_snapshot = DoubaoSnapshot(
        window_found=False,
        window_visible=False,
        text="",
        rect=None,
    )
    controller._poll_once()
    assert controller.get_session_logs()

    controller.clear_session_logs()

    assert controller.get_session_logs() == []

from __future__ import annotations

import time

import src.doubaoplus.controller as controller_mod
from src.doubaoplus.config import AppSettings
from src.doubaoplus.doubao_reader import DoubaoSnapshot, Rect


class _FakeRoot:
    def __init__(self) -> None:
        self.clipboard_value = ""

    def after(self, delay, callback):
        return "after-id"

    def after_cancel(self, after_id):
        return None

    def clipboard_clear(self):
        self.clipboard_value = ""
        return None

    def clipboard_append(self, text):
        self.clipboard_value = text
        return None

    def update_idletasks(self):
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
        self.show_calls = 0
        self.hide_calls = 0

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
        self.show_calls += 1

    def hide(self) -> None:
        self.visible = False
        self.hide_calls += 1

    def window_handle(self) -> int:
        return 0


def test_preview_stays_hidden_until_trigger(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_keyword_trigger=False, enable_hotkey_trigger=True),
        status_cb=lambda _m: None,
    )

    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text="这是一段正常转写文本",
        rect=Rect(1200, 1100, 2250, 1320),
    )
    controller._last_text = "这是一段正常转写文本"
    controller._last_text_change_ms = time.monotonic() * 1000 - 1200
    controller._pending_keyword_eval = True

    controller._poll_once()

    assert controller._preview_visible is False
    assert controller._preview.show_calls == 0


def test_keyword_disabled_skips_keyword_evaluation(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_keyword_trigger=False, enable_hotkey_trigger=False),
        status_cb=lambda _m: None,
    )

    sample_text = "我说一段话，最后有关键词 括号优化"
    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text=sample_text,
        rect=Rect(1200, 1100, 2250, 1320),
    )
    controller._last_text = sample_text
    controller._last_text_change_ms = time.monotonic() * 1000 - (controller._settings.silence_ms + 60)
    controller._pending_keyword_eval = True

    controller._poll_once()

    assert controller._optimizing is False
    assert controller.get_request_logs() == []
    assert controller._preview.statuses[-1].startswith("Hotkey ready:")


def test_hotkey_trigger_uses_active_session_text(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    class _ConfiguredClient:
        configured = True

    sent: list[str] = []

    controller._client = _ConfiguredClient()
    controller._run_optimization_async = lambda text: sent.append(text)
    controller._running = True
    controller._active_session_full_text = "这是热键触发测试文本"
    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text="这是热键触发测试文本",
        rect=Rect(1200, 1100, 2250, 1320),
    )

    controller._on_hotkey_pressed_ui()

    assert sent == ["这是热键触发测试文本"]
    assert controller._preview_visible is True
    assert controller._preview.show_calls == 1
    logs = controller.get_request_logs()
    assert any("Hotkey detected" in item.message for item in logs)
    assert any(item.phase == controller_mod.RequestPhase.SENT for item in logs)


def test_optimize_success_sets_waiting_inject(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    controller._on_optimize_success("优化结果")

    assert controller._awaiting_inject is True
    assert controller._optimized_result_text == "优化结果"
    assert controller._preview.statuses[-1].startswith("Ready.")


def test_enter_hotkey_inject_success(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    root = _FakeRoot()
    controller = controller_mod.AppController(
        root=root,
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    called: list[str] = []

    controller._running = True
    controller._awaiting_inject = True
    controller._optimized_result_text = "回填文本"
    controller._try_inject_optimized_text = lambda text: called.append(text) or controller_mod.InjectResult(
        reason=controller_mod.InjectReason.WINDOW_ONLY_SUCCESS,
        window_focus_ok=True,
        keys_sent_ok=True,
        control_verified=False,
    )
    controller._is_doubao_window_foreground = lambda _snapshot: False

    controller._on_inject_hotkey_pressed_ui()

    assert called == ["回填文本"]
    assert controller._awaiting_inject is False
    assert controller._preview.statuses[-1] == "Inject sent (window ok, control unverified)"


def test_enter_hotkey_ignored_when_not_waiting_inject(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    called: list[str] = []
    controller._running = True
    controller._awaiting_inject = False
    controller._optimized_result_text = "回填文本"
    controller._try_inject_optimized_text = lambda text: called.append(text) or controller_mod.InjectResult(
        reason=controller_mod.InjectReason.WINDOW_ONLY_SUCCESS
    )

    controller._on_inject_hotkey_pressed_ui()

    assert called == []
    assert controller._awaiting_inject is False


def test_enter_hotkey_fallback_to_clipboard(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    root = _FakeRoot()
    controller = controller_mod.AppController(
        root=root,
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    controller._running = True
    controller._awaiting_inject = True
    controller._optimized_result_text = "回填失败文本"
    controller._try_inject_optimized_text = lambda _text: controller_mod.InjectResult(
        reason=controller_mod.InjectReason.NO_TARGET
    )
    controller._is_doubao_window_foreground = lambda _snapshot: False

    controller._on_inject_hotkey_pressed_ui()

    assert controller._awaiting_inject is False
    assert root.clipboard_value == "回填失败文本"
    assert controller._preview.statuses[-1].startswith("No valid locked target")


def test_inject_detail_records_reason_and_target(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    controller._running = True
    controller._awaiting_inject = True
    controller._optimized_result_text = "测试文本"
    controller._inject_target = controller_mod.InjectTarget(
        hwnd=12345,
        title="TargetWindow",
        class_name="Edit",
        process_id=5678,
        process_name="notepad.exe",
        captured_ms=time.monotonic() * 1000,
    )
    controller._try_inject_optimized_text = lambda _text: controller_mod.InjectResult(
        reason=controller_mod.InjectReason.WINDOW_ONLY_SUCCESS,
        window_focus_ok=True,
        keys_sent_ok=True,
        control_verified=False,
    )

    controller._on_inject_hotkey_pressed_ui()
    detail = controller.get_last_inject_detail()
    assert detail is not None
    assert detail.reason == controller_mod.InjectReason.WINDOW_ONLY_SUCCESS.value
    assert detail.target_hwnd == 12345
    assert detail.target_process == "notepad.exe"
    assert detail.overlay_close_method in {"skipped", "legacy_bool", "disabled"}
    assert isinstance(detail.focus_restored_to_target, bool)


def test_enter_hotkey_success_attempts_overlay_close(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    overlay_calls: list[int] = []
    controller._running = True
    controller._awaiting_inject = True
    controller._optimized_result_text = "测试文本"
    controller._latest_snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text="语音中",
        rect=Rect(1200, 1100, 2250, 1320),
        window_hwnd=777,
    )
    controller._try_close_doubao_overlay = lambda snapshot: overlay_calls.append(
        int(getattr(snapshot, "window_hwnd", 0) or 0)
    ) or True
    controller._try_inject_optimized_text = lambda _text: controller_mod.InjectResult(
        reason=controller_mod.InjectReason.WINDOW_ONLY_SUCCESS,
        window_focus_ok=True,
        keys_sent_ok=True,
        control_verified=False,
    )

    controller._on_inject_hotkey_pressed_ui()

    assert overlay_calls == [777]
    logs = controller.get_request_logs()
    assert any("overlay_closed=True" in item.message for item in logs)


def test_overlay_close_skipped_when_process_not_doubao(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text="语音中",
        rect=Rect(1200, 1100, 2250, 1320),
        window_hwnd=777,
    )

    monkeypatch.setattr(controller_mod, "_win_is_window", lambda _hwnd: True)
    monkeypatch.setattr(controller_mod, "_win_get_rect", lambda _hwnd: (1200, 1100, 2250, 1320))
    monkeypatch.setattr(controller_mod, "_win_get_process_id", lambda _hwnd: 11111)
    monkeypatch.setattr(controller_mod, "_win_get_process_name", lambda _pid: "notepad.exe")
    monkeypatch.setattr(controller_mod, "_win_get_class_name", lambda _hwnd: "Chrome_WidgetWin_1")

    result = controller._try_close_doubao_overlay(snapshot)

    assert result.attempted is False
    assert result.method == "skipped"
    assert result.fail_reason.startswith("process_mismatch:")


def test_overlay_close_promotes_child_hwnd_to_toplevel(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    snapshot = DoubaoSnapshot(
        window_found=True,
        window_visible=True,
        text="语音中",
        rect=Rect(480, 978, 1266, 1269),
        window_hwnd=111,
    )

    rect_map = {
        111: (480, 978, 1266, 1269),  # child hwnd from snapshot
        222: (470, 968, 1276, 1279),  # promoted top-level window
    }
    class_map = {
        111: "Chrome_RenderWidgetHostHWND",
        222: "Chrome_WidgetWin_1",
    }

    monkeypatch.setattr(controller_mod, "_win_is_window", lambda hwnd: hwnd in {111, 222})
    monkeypatch.setattr(controller_mod, "_win_get_rect", lambda hwnd: rect_map.get(hwnd))
    monkeypatch.setattr(controller_mod, "_win_get_process_id", lambda _hwnd: 49916)
    monkeypatch.setattr(controller_mod, "_win_get_process_name", lambda _pid: "Doubao.exe")
    monkeypatch.setattr(controller_mod, "_win_get_class_name", lambda hwnd: class_map.get(hwnd, ""))
    monkeypatch.setattr(
        controller_mod,
        "_win_get_ancestor_hwnd",
        lambda hwnd, _mode: 222 if hwnd == 111 else 0,
    )

    valid, close_hwnd, reason = controller._validate_doubao_overlay_target(snapshot)

    assert valid is True
    assert close_hwnd == 222
    assert reason.startswith("promoted:")


def test_focus_memory_ignores_doubao_process(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    monkeypatch.setattr(controller_mod, "_win_get_foreground_hwnd", lambda: 2001)
    monkeypatch.setattr(controller_mod, "_win_is_window", lambda _hwnd: True)
    monkeypatch.setattr(controller_mod, "_win_get_window_title", lambda _hwnd: "")
    monkeypatch.setattr(controller_mod, "_win_get_class_name", lambda _hwnd: "Chrome_WidgetWin_1")
    monkeypatch.setattr(controller_mod, "_win_get_process_id", lambda _hwnd: 49916)
    monkeypatch.setattr(controller_mod, "_win_get_process_name", lambda _pid: "Doubao.exe")

    controller._poll_focus_memory_once()

    assert controller._remembered_target_hwnd == 0
    logs = controller.get_request_logs()
    assert any("Ignored target candidate (process_doubao)" in item.message for item in logs)


def test_focus_memory_promotes_render_widget_target(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    monkeypatch.setattr(controller_mod, "_win_get_foreground_hwnd", lambda: 101)
    monkeypatch.setattr(controller_mod, "_win_is_window", lambda hwnd: hwnd in {101, 202})
    monkeypatch.setattr(
        controller_mod,
        "_win_get_window_title",
        lambda hwnd: "Visual Studio Code" if hwnd == 202 else "",
    )
    monkeypatch.setattr(
        controller_mod,
        "_win_get_class_name",
        lambda hwnd: "Chrome_RenderWidgetHostHWND" if hwnd == 101 else "Chrome_WidgetWin_1",
    )
    monkeypatch.setattr(controller_mod, "_win_get_process_id", lambda _hwnd: 30001)
    monkeypatch.setattr(controller_mod, "_win_get_process_name", lambda _pid: "Code.exe")
    monkeypatch.setattr(
        controller_mod,
        "_win_get_ancestor_hwnd",
        lambda hwnd, _mode: 202 if hwnd == 101 else 0,
    )

    controller._poll_focus_memory_once()

    assert controller._remembered_target_hwnd == 202
    assert controller._remembered_target_process_name == "Code.exe"
    assert controller._remembered_target_class_name == "Chrome_WidgetWin_1"


def test_capture_rejects_remembered_doubao_target(monkeypatch) -> None:
    monkeypatch.setattr(controller_mod, "DockedPreviewWindow", _FakePreview)
    controller = controller_mod.AppController(
        root=_FakeRoot(),
        settings=AppSettings(enable_hotkey_trigger=True, enable_keyword_trigger=False),
        status_cb=lambda _m: None,
    )

    controller._remembered_target_hwnd = 3001
    controller._remembered_target_title = ""
    controller._remembered_target_updated_ms = time.monotonic() * 1000
    controller._remembered_target_process_name = "Doubao.exe"
    controller._remembered_target_class_name = "Chrome_WidgetWin_1"

    monkeypatch.setattr(controller_mod, "_win_is_window", lambda _hwnd: True)
    monkeypatch.setattr(controller_mod, "_win_get_process_id", lambda _hwnd: 49916)
    monkeypatch.setattr(controller_mod, "_win_get_process_name", lambda _pid: "Doubao.exe")
    monkeypatch.setattr(controller_mod, "_win_get_window_title", lambda _hwnd: "")
    monkeypatch.setattr(controller_mod, "_win_get_class_name", lambda _hwnd: "Chrome_WidgetWin_1")

    controller._capture_inject_target_from_memory()

    assert controller._inject_target is None
    logs = controller.get_request_logs()
    assert any("Remembered target rejected (process=doubao.exe)" in item.message for item in logs)

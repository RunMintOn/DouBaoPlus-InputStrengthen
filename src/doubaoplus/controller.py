from __future__ import annotations

from collections import deque
import ctypes
from dataclasses import dataclass, replace
from enum import Enum
import hashlib
import threading
import time
import tkinter as tk
from typing import Callable

from . import doubao_reader as reader_module
from .config import AppSettings
from .doubao_reader import DoubaoReader, DoubaoSnapshot, Rect
from .llm_client import DebugSendResult, LLMRequestConfig, OpenAICompatibleClient
from .preview_window import DockedPreviewWindow
from .trigger import detect_trigger_with_tail_window


_MOD_SHIFT = 0x0004
_VK_RETURN = 0x0D
_HOTKEY_ID_OPTIMIZE = 0x0DB0
_HOTKEY_ID_INJECT = 0x0DB1
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_PM_REMOVE = 0x0001
_SW_RESTORE = 9
_KEYEVENTF_KEYUP = 0x0002
_VK_CONTROL = 0x11
_VK_V = 0x56
_VK_ESCAPE = 0x1B
_WM_KEYDOWN = 0x0100
_WM_KEYUP = 0x0101
_GA_ROOT = 2
_GA_ROOTOWNER = 3
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_FOCUS_MEMORY_POLL_MS = 160
_FOCUS_MEMORY_DEBOUNCE_MS = 220
_FOCUS_MEMORY_TTL_MS = 120_000
_LOCKED_TARGET_TTL_MS = 8_000
_FOCUS_IGNORE_LOG_COOLDOWN_MS = 2500
_AUTO_HIDE_PREVIEW_AFTER_INJECT = True
_OVERLAY_CLOSE_VERIFY_STEPS = 6
_OVERLAY_CLOSE_STEP_SECONDS = 0.035
_DOUBAO_WINDOW_TITLE_HINTS = ("doubao", "豆包")
_DOUBAO_PROCESS_HINTS = ("doubao.exe",)

try:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
except Exception:  # pragma: no cover - non-Windows runtime
    _user32 = None
    _kernel32 = None


class _WinMsg(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint),
        ("pt_x", ctypes.c_long),
        ("pt_y", ctypes.c_long),
    ]


class _WinRect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class GlobalHotkeyListener:
    def __init__(
        self,
        hotkey_id: int,
        label: str,
        modifiers: int,
        vk: int,
        on_hotkey: Callable[[], None],
    ) -> None:
        self._hotkey_id = hotkey_id
        self._label = label
        self._modifiers = modifiers
        self._vk = vk
        self._on_hotkey = on_hotkey
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._start_ok = False
        self._start_msg = ""

    def start(self) -> tuple[bool, str]:
        if _user32 is None or _kernel32 is None:
            return False, "Windows hotkey API unavailable"
        if self._thread is not None and self._thread.is_alive():
            return True, f"Hotkey already active: {self._label}"

        self._stop.clear()
        self._ready.clear()
        self._start_ok = False
        self._start_msg = ""
        self._thread_id = 0
        self._thread = threading.Thread(target=self._thread_main, daemon=True, name="DBPHotkey")
        self._thread.start()
        if not self._ready.wait(timeout=1.5):
            return False, "Hotkey worker startup timeout"
        return self._start_ok, self._start_msg

    def stop(self) -> None:
        self._stop.set()
        if _user32 is not None and self._thread_id:
            _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.2)
        self._thread = None
        self._thread_id = 0

    def _thread_main(self) -> None:
        assert _user32 is not None and _kernel32 is not None

        self._thread_id = int(_kernel32.GetCurrentThreadId())
        registered = False
        try:
            ok = bool(_user32.RegisterHotKey(None, self._hotkey_id, self._modifiers, self._vk))
            if not ok:
                err = ctypes.get_last_error()
                self._start_ok = False
                self._start_msg = f"RegisterHotKey failed (WinError {err})"
                self._ready.set()
                return

            registered = True
            self._start_ok = True
            self._start_msg = f"Hotkey ready: {self._label}"
            self._ready.set()

            msg = _WinMsg()
            while not self._stop.is_set():
                has_msg = bool(_user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, _PM_REMOVE))
                if not has_msg:
                    self._stop.wait(0.03)
                    continue
                if msg.message == _WM_QUIT:
                    break
                if msg.message == _WM_HOTKEY and int(msg.wParam) == self._hotkey_id:
                    try:
                        self._on_hotkey()
                    except Exception:
                        pass
                    continue
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if registered:
                _user32.UnregisterHotKey(None, self._hotkey_id)
            if not self._ready.is_set():
                self._start_ok = False
                self._start_msg = "Hotkey worker stopped before ready"
                self._ready.set()


def _win_get_foreground_hwnd() -> int:
    if _user32 is None:
        return 0
    try:
        return int(_user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def _win_is_window(hwnd: int) -> bool:
    if _user32 is None or hwnd <= 0:
        return False
    try:
        return bool(_user32.IsWindow(ctypes.c_void_p(hwnd)))
    except Exception:
        return False


def _win_is_window_visible(hwnd: int) -> bool:
    if _user32 is None or hwnd <= 0:
        return False
    try:
        return bool(_user32.IsWindowVisible(ctypes.c_void_p(hwnd)))
    except Exception:
        return False


def _win_get_ancestor_hwnd(hwnd: int, mode: int) -> int:
    if _user32 is None or hwnd <= 0:
        return 0
    try:
        return int(_user32.GetAncestor(ctypes.c_void_p(hwnd), ctypes.c_uint(mode)) or 0)
    except Exception:
        return 0


def _win_get_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if _user32 is None or hwnd <= 0:
        return None
    rect = _WinRect()
    try:
        ok = bool(_user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)))
    except Exception:
        return None
    if not ok:
        return None
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def _win_get_window_title(hwnd: int) -> str:
    if _user32 is None or hwnd <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(512)
    try:
        count = int(_user32.GetWindowTextW(ctypes.c_void_p(hwnd), buffer, len(buffer)))
    except Exception:
        return ""
    if count <= 0:
        return ""
    return str(buffer.value or "").strip()


def _win_get_class_name(hwnd: int) -> str:
    if _user32 is None or hwnd <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(256)
    try:
        count = int(_user32.GetClassNameW(ctypes.c_void_p(hwnd), buffer, len(buffer)))
    except Exception:
        return ""
    if count <= 0:
        return ""
    return str(buffer.value or "").strip()


def _win_get_process_id(hwnd: int) -> int:
    if _user32 is None or hwnd <= 0:
        return 0
    pid = ctypes.c_uint(0)
    try:
        _user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    except Exception:
        return 0
    return int(pid.value or 0)


def _win_get_process_name(process_id: int) -> str:
    if _kernel32 is None or process_id <= 0:
        return ""
    try:
        open_process = _kernel32.OpenProcess
        open_process.restype = ctypes.c_void_p
        handle = open_process(_PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    except Exception:
        return ""
    if not handle:
        return ""

    try:
        query_full_name = _kernel32.QueryFullProcessImageNameW
        buffer_len = ctypes.c_ulong(1024)
        buffer = ctypes.create_unicode_buffer(buffer_len.value)
        ok = bool(query_full_name(ctypes.c_void_p(handle), 0, buffer, ctypes.byref(buffer_len)))
        if not ok:
            return ""
        full_path = str(buffer.value or "").strip()
        if not full_path:
            return ""
        return full_path.rsplit("\\", 1)[-1]
    except Exception:
        return ""
    finally:
        try:
            _kernel32.CloseHandle(ctypes.c_void_p(handle))
        except Exception:
            pass


def _win_focus_window(hwnd: int) -> bool:
    if _user32 is None or hwnd <= 0:
        return False
    if not _win_is_window(hwnd):
        return False
    try:
        _user32.ShowWindow(ctypes.c_void_p(hwnd), _SW_RESTORE)
    except Exception:
        pass
    try:
        _user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    except Exception:
        return False
    if _win_get_foreground_hwnd() == hwnd:
        return True
    for _ in range(4):
        time.sleep(0.015)
        if _win_get_foreground_hwnd() == hwnd:
            return True
    return False


def _send_ctrl_v() -> bool:
    if _user32 is None:
        return False
    try:
        _user32.keybd_event(_VK_CONTROL, 0, 0, 0)
        _user32.keybd_event(_VK_V, 0, 0, 0)
        _user32.keybd_event(_VK_V, 0, _KEYEVENTF_KEYUP, 0)
        _user32.keybd_event(_VK_CONTROL, 0, _KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        return False


def _send_escape_key_global() -> bool:
    if _user32 is None:
        return False
    try:
        _user32.keybd_event(_VK_ESCAPE, 0, 0, 0)
        _user32.keybd_event(_VK_ESCAPE, 0, _KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        return False


def _win_post_escape(hwnd: int) -> bool:
    if _user32 is None or hwnd <= 0:
        return False
    if not _win_is_window(hwnd):
        return False
    try:
        _user32.PostMessageW(ctypes.c_void_p(hwnd), _WM_KEYDOWN, _VK_ESCAPE, 0)
        _user32.PostMessageW(ctypes.c_void_p(hwnd), _WM_KEYUP, _VK_ESCAPE, 0)
        return True
    except Exception:
        return False


class RequestPhase(str, Enum):
    IDLE = "idle"
    TRIGGERED = "triggered"
    SENT = "sent"
    WAITING = "waiting"
    SUCCESS = "success"
    ERROR = "error"
    RATE_LIMITED = "rate_limited"


class InjectReason(str, Enum):
    NO_TARGET = "no_target"
    TARGET_CLOSED = "target_closed"
    FOCUS_FAILED = "focus_failed"
    SEND_KEYS_FAILED = "send_keys_failed"
    WINDOW_ONLY_SUCCESS = "window_only_success"
    CONFIRMED_SUCCESS = "confirmed_success"


@dataclass(slots=True)
class InjectTarget:
    hwnd: int
    title: str
    class_name: str
    process_id: int
    process_name: str
    captured_ms: float


@dataclass(slots=True)
class InjectResult:
    reason: InjectReason
    window_focus_ok: bool = False
    keys_sent_ok: bool = False
    control_verified: bool = False

    @property
    def succeeded(self) -> bool:
        return self.reason in {
            InjectReason.WINDOW_ONLY_SUCCESS,
            InjectReason.CONFIRMED_SUCCESS,
        }


@dataclass(slots=True)
class InjectDetail:
    timestamp_ms: float
    reason: str
    status: str
    target_hwnd: int
    target_title: str
    target_class: str
    target_pid: int
    target_process: str
    target_age_ms: int | None
    window_focus_ok: bool
    keys_sent_ok: bool
    control_verified: bool
    clipboard_fallback: bool
    overlay_close_attempted: bool
    overlay_close_method: str
    overlay_close_verified: bool
    overlay_close_fail_reason: str
    focus_restored_to_target: bool


@dataclass(slots=True)
class OverlayCloseResult:
    attempted: bool
    method: str
    verified: bool
    fail_reason: str
    doubao_hwnd: int = 0


@dataclass(slots=True)
class RequestLogEntry:
    timestamp_ms: float
    phase: RequestPhase
    model: str
    text_preview: str
    latency_ms: int | None
    message: str


@dataclass(slots=True)
class SessionLogEntry:
    session_id: str
    started_at_ms: float
    ended_at_ms: float | None
    model: str
    full_text: str
    text_len: int
    final_reason: str
    keyword_detected: bool
    trigger_text_preview: str | None


class RequestLogStore:
    def __init__(self, max_entries: int = 50) -> None:
        self._entries: deque[RequestLogEntry] = deque(maxlen=max_entries)
        self._lock = threading.Lock()

    def add(self, entry: RequestLogEntry) -> None:
        with self._lock:
            self._entries.append(entry)

    def list(self) -> list[RequestLogEntry]:
        with self._lock:
            return list(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


class SessionLogStore:
    def __init__(self, max_entries: int = 50) -> None:
        self._entries: deque[SessionLogEntry] = deque(maxlen=max_entries)
        self._lock = threading.Lock()

    def add(self, entry: SessionLogEntry) -> None:
        with self._lock:
            self._entries.append(entry)

    def list(self) -> list[SessionLogEntry]:
        with self._lock:
            return list(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


class AppController:
    def __init__(self, root: tk.Tk, settings: AppSettings, status_cb) -> None:
        self._root = root
        self._status_cb = status_cb
        self._settings = settings.normalized()

        self._reader = DoubaoReader(debug=self._settings.debug_detection)
        self._client = self._make_client(self._settings)
        self._preview = DockedPreviewWindow(
            root,
            self._settings.preview_width,
            self._settings.preview_height,
            self._settings.preview_gap,
        )

        self._running = False
        self._optimizing = False
        self._preview_visible = False

        self._last_text = ""
        self._last_text_change_ms = 0.0
        self._pending_keyword_eval = False
        self._last_hash = ""
        self._last_opt_ms = 0.0
        self._last_request_ms = 0.0
        self._request_started_ms = 0.0
        self._request_text_preview = ""
        self._global_cooldown_ms = 5000
        self._last_main_status = ""
        self._last_preview_status = ""
        self._last_phase = ""
        self._optimized_result_text = ""
        self._awaiting_inject = False
        self._inject_target: InjectTarget | None = None
        self._last_inject_detail: InjectDetail | None = None
        self._remembered_target_hwnd = 0
        self._remembered_target_title = ""
        self._remembered_target_process_name = ""
        self._remembered_target_class_name = ""
        self._remembered_target_updated_ms = 0.0
        self._focus_candidate_hwnd = 0
        self._focus_candidate_since_ms = 0.0
        self._last_focus_ignored_key = ""
        self._last_focus_ignored_log_ms = 0.0
        self._last_attached_rect: Rect | None = None
        self._request_logs = RequestLogStore(max_entries=50)
        self._session_logs = SessionLogStore(max_entries=50)
        self._active_session_id: str | None = None
        self._active_session_started_ms = 0.0
        self._active_session_full_text = ""
        self._active_session_keyword_detected = False
        self._active_session_trigger_preview: str | None = None

        self._ui_after_id: str | None = None
        self._focus_after_id: str | None = None
        self._reader_stop = threading.Event()
        self._reader_thread: threading.Thread | None = None
        self._snapshot_lock = threading.Lock()
        self._latest_snapshot: DoubaoSnapshot | None = None
        self._optimize_hotkey_listener: GlobalHotkeyListener | None = None
        self._inject_hotkey_listener: GlobalHotkeyListener | None = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._set_phase(RequestPhase.IDLE)
        self._set_status("Listening")
        self._start_hotkey_listeners_if_needed()
        self._start_reader_worker()
        self._schedule_focus_memory_poll()
        self._schedule_poll()

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._ui_after_id is not None:
            try:
                self._root.after_cancel(self._ui_after_id)
            except tk.TclError:
                pass
            self._ui_after_id = None
        if self._focus_after_id is not None:
            try:
                self._root.after_cancel(self._focus_after_id)
            except tk.TclError:
                pass
            self._focus_after_id = None
        self._stop_hotkey_listeners()
        self._stop_reader_worker()
        self._finalize_active_session("app_stopped")
        self._last_text = ""
        self._pending_keyword_eval = False
        self._optimized_result_text = ""
        self._awaiting_inject = False
        self._inject_target = None
        self._last_inject_detail = None
        self._remembered_target_hwnd = 0
        self._remembered_target_title = ""
        self._remembered_target_process_name = ""
        self._remembered_target_class_name = ""
        self._remembered_target_updated_ms = 0.0
        self._focus_candidate_hwnd = 0
        self._focus_candidate_since_ms = 0.0
        self._last_focus_ignored_key = ""
        self._last_focus_ignored_log_ms = 0.0
        self._set_phase(RequestPhase.IDLE)
        self._set_status("Stopped")

    def shutdown(self) -> None:
        self.stop()
        self._preview.hide()
        self._preview_visible = False

    def show_preview(self) -> None:
        self._preview.show()
        self._preview_visible = True

    def hide_preview(self) -> None:
        self._preview.hide()
        self._preview_visible = False

    def current_settings(self) -> AppSettings:
        return replace(self._settings)

    def apply_settings(self, settings: AppSettings) -> None:
        self._settings = settings.normalized()
        self._client = self._make_client(self._settings)
        self._preview.update_dimensions(
            self._settings.preview_width,
            self._settings.preview_height,
            self._settings.preview_gap,
        )
        self._reader.set_debug(self._settings.debug_detection)
        self._pending_keyword_eval = False
        self._restart_hotkey_listeners_if_running()
        self._set_status("Settings applied")

    def test_settings(self, settings: AppSettings) -> tuple[bool, str]:
        temp_client = self._make_client(settings.normalized())
        return temp_client.test_connection()

    def fetch_models(self, settings: AppSettings) -> tuple[bool, list[str] | str]:
        temp_client = self._make_client(settings.normalized())
        return temp_client.list_models()

    def debug_send_once(self, settings: AppSettings, text: str) -> DebugSendResult:
        normalized = settings.normalized()
        client = self._make_client(normalized)
        preview = self._to_preview_text(text)
        self._request_logs.add(
            RequestLogEntry(
                timestamp_ms=time.time() * 1000,
                phase=RequestPhase.IDLE,
                model=normalized.model,
                text_preview=preview,
                latency_ms=None,
                message="DEBUG send started",
            )
        )

        result = client.debug_send_once(text)
        log_phase = RequestPhase.SUCCESS if result.ok else RequestPhase.ERROR
        log_msg = (
            f"DEBUG ok ({result.latency_ms} ms)"
            if result.ok
            else f"DEBUG error: {(result.error_message or 'unknown error')[:160]}"
        )
        self._request_logs.add(
            RequestLogEntry(
                timestamp_ms=time.time() * 1000,
                phase=log_phase,
                model=normalized.model,
                text_preview=result.request_text_preview or preview,
                latency_ms=result.latency_ms,
                message=log_msg,
            )
        )
        return result

    def get_request_logs(self) -> list[RequestLogEntry]:
        return self._request_logs.list()

    def clear_request_logs(self) -> None:
        self._request_logs.clear()

    def get_session_logs(self) -> list[SessionLogEntry]:
        return self._session_logs.list()

    def clear_session_logs(self) -> None:
        self._session_logs.clear()

    def get_last_inject_detail(self) -> InjectDetail | None:
        if self._last_inject_detail is None:
            return None
        return replace(self._last_inject_detail)

    def get_locked_target_summary(self) -> str:
        hwnd = int(self._remembered_target_hwnd or 0)
        if hwnd <= 0:
            return "Locked target: <none>"
        if not _win_is_window(hwnd):
            return "Locked target: <invalid>"
        age_ms = int((time.monotonic() * 1000) - self._remembered_target_updated_ms)
        title = _win_get_window_title(hwnd) or self._remembered_target_title or "<no_title>"
        process_id = _win_get_process_id(hwnd)
        process_name = (
            _win_get_process_name(process_id)
            or self._remembered_target_process_name
            or "<unknown_process>"
        )
        return (
            f"Locked target: {process_name}({process_id}) "
            f'hwnd={hwnd} age={age_ms}ms title="{title}"'
        )

    def _schedule_focus_memory_poll(self) -> None:
        if not self._running:
            return
        self._poll_focus_memory_once()
        self._focus_after_id = self._root.after(_FOCUS_MEMORY_POLL_MS, self._schedule_focus_memory_poll)

    def _poll_focus_memory_once(self) -> None:
        hwnd = _win_get_foreground_hwnd()
        if hwnd <= 0 or not _win_is_window(hwnd):
            return

        snapshot = self._get_latest_snapshot()
        if self._is_ignored_hwnd(hwnd) or self._is_hwnd_matching_doubao_window(hwnd, snapshot):
            self._clear_focus_candidate_if_same(hwnd)
            return

        title = _win_get_window_title(hwnd)
        class_name = _win_get_class_name(hwnd)
        process_id = _win_get_process_id(hwnd)
        process_name = _win_get_process_name(process_id)
        title_lower = title.lower()
        if any(hint in title_lower for hint in _DOUBAO_WINDOW_TITLE_HINTS):
            self._log_ignored_focus_candidate(
                reason="title_hint",
                hwnd=hwnd,
                title=title,
                process_name=process_name,
            )
            self._clear_focus_candidate_if_same(hwnd)
            return
        if self._is_doubao_process_name(process_name):
            self._log_ignored_focus_candidate(
                reason="process_doubao",
                hwnd=hwnd,
                title=title,
                process_name=process_name,
            )
            self._clear_focus_candidate_if_same(hwnd)
            return

        resolved_hwnd, promote_reason = self._resolve_lock_target_hwnd(hwnd, snapshot)
        if resolved_hwnd != hwnd and _win_is_window(resolved_hwnd):
            hwnd = resolved_hwnd
            process_id = _win_get_process_id(hwnd)
            process_name = _win_get_process_name(process_id)
            title = _win_get_window_title(hwnd)
            class_name = _win_get_class_name(hwnd)
            if self._is_doubao_process_name(process_name):
                self._clear_focus_candidate_if_same(hwnd)
                return
            if self._is_ignored_hwnd(hwnd) or self._is_hwnd_matching_doubao_window(hwnd, snapshot):
                self._clear_focus_candidate_if_same(hwnd)
                return
            self._log_target_promotion(
                reason=promote_reason,
                hwnd=hwnd,
                title=title,
                process_name=process_name,
            )

        now_ms = time.monotonic() * 1000
        self._focus_candidate_hwnd = hwnd
        self._focus_candidate_since_ms = now_ms
        self._remembered_target_hwnd = hwnd
        self._remembered_target_title = title
        self._remembered_target_process_name = process_name
        self._remembered_target_class_name = class_name
        self._remembered_target_updated_ms = now_ms

    def _resolve_lock_target_hwnd(
        self,
        hwnd: int,
        snapshot: DoubaoSnapshot | None,
    ) -> tuple[int, str]:
        if hwnd <= 0 or not _win_is_window(hwnd):
            return hwnd, "invalid_hwnd"

        class_name = _win_get_class_name(hwnd).lower()
        # VSCode/Chromium editors often expose focused child as RenderWidget.
        if "renderwidgethost" not in class_name:
            return hwnd, "no_promotion_needed"

        promoted_hwnd, reason = self._promote_input_target_hwnd(hwnd, snapshot)
        if promoted_hwnd > 0 and promoted_hwnd != hwnd:
            return promoted_hwnd, reason
        return hwnd, "promotion_failed_keep_child"

    def _promote_input_target_hwnd(
        self,
        hwnd: int,
        snapshot: DoubaoSnapshot | None,
    ) -> tuple[int, str]:
        candidates: list[int] = []
        for mode in (_GA_ROOTOWNER, _GA_ROOT):
            candidate = _win_get_ancestor_hwnd(hwnd, mode)
            if candidate > 0:
                candidates.append(candidate)

        seen: set[int] = set()
        for candidate in candidates:
            if candidate in seen:
                continue
            seen.add(candidate)
            if not _win_is_window(candidate):
                continue
            if self._is_ignored_hwnd(candidate):
                continue
            if self._is_hwnd_matching_doubao_window(candidate, snapshot):
                continue

            process_id = _win_get_process_id(candidate)
            process_name = _win_get_process_name(process_id)
            if self._is_doubao_process_name(process_name):
                continue

            source_class = _win_get_class_name(hwnd).lower() or "<unknown_class>"
            target_class = _win_get_class_name(candidate).lower() or "<unknown_class>"
            return candidate, f"input_promoted:{source_class}->{target_class}"

        return 0, "input_promote_no_candidate"

    def _clear_focus_candidate_if_same(self, hwnd: int) -> None:
        if self._focus_candidate_hwnd != hwnd:
            return
        self._focus_candidate_hwnd = 0
        self._focus_candidate_since_ms = 0.0

    @staticmethod
    def _is_doubao_process_name(process_name: str) -> bool:
        normalized = (process_name or "").strip().lower()
        if not normalized:
            return False
        return any(
            normalized == hint or normalized.endswith(hint)
            for hint in _DOUBAO_PROCESS_HINTS
        )

    def _log_ignored_focus_candidate(
        self,
        reason: str,
        hwnd: int,
        title: str,
        process_name: str,
    ) -> None:
        now_ms = time.monotonic() * 1000
        key = f"{reason}:{hwnd}:{(process_name or '').lower()}"
        if (
            key == self._last_focus_ignored_key
            and (now_ms - self._last_focus_ignored_log_ms) < _FOCUS_IGNORE_LOG_COOLDOWN_MS
        ):
            return
        self._last_focus_ignored_key = key
        self._last_focus_ignored_log_ms = now_ms
        safe_title = title or "<no_title>"
        safe_process = process_name or "<unknown_process>"
        self._append_request_log(
            phase=RequestPhase.IDLE,
            text="",
            message=(
                f"Ignored target candidate ({reason}): "
                f"process={safe_process}, title=\"{safe_title}\", hwnd={hwnd}"
            ),
            latency_ms=None,
        )

    def _log_target_promotion(
        self,
        reason: str,
        hwnd: int,
        title: str,
        process_name: str,
    ) -> None:
        now_ms = time.monotonic() * 1000
        key = f"promote:{reason}:{hwnd}:{(process_name or '').lower()}"
        if (
            key == self._last_focus_ignored_key
            and (now_ms - self._last_focus_ignored_log_ms) < _FOCUS_IGNORE_LOG_COOLDOWN_MS
        ):
            return
        self._last_focus_ignored_key = key
        self._last_focus_ignored_log_ms = now_ms
        safe_title = title or "<no_title>"
        safe_process = process_name or "<unknown_process>"
        self._append_request_log(
            phase=RequestPhase.IDLE,
            text="",
            message=(
                f"Locked target promoted ({reason}): "
                f'process={safe_process}, title="{safe_title}", hwnd={hwnd}'
            ),
            latency_ms=None,
        )

    def _schedule_poll(self) -> None:
        if not self._running:
            return
        self._poll_once()
        self._ui_after_id = self._root.after(self._settings.poll_ms, self._schedule_poll)

    def _poll_once(self) -> None:
        snapshot = self._get_latest_snapshot()
        if snapshot is None:
            return
        now_ms = time.monotonic() * 1000

        if not snapshot.window_found:
            self._ensure_preview_hidden()
            self._finalize_active_session("window_closed")
            self._last_text = ""
            self._pending_keyword_eval = False
            self._set_phase(RequestPhase.IDLE)
            self._set_preview_status("Waiting for Doubao voice window")
            self._set_status("Waiting for Doubao voice window")
            return

        if self._preview_visible and snapshot.window_visible and snapshot.rect is not None:
            if self._should_reposition(snapshot.rect):
                self._preview.attach_to(snapshot.rect)
                self._last_attached_rect = snapshot.rect

        # Keep request lifecycle status stable while model call is in-flight.
        if self._optimizing:
            return

        current_text = (snapshot.text or "").strip()
        if not current_text:
            self._last_text = ""
            self._pending_keyword_eval = False
            self._set_phase(RequestPhase.IDLE)
            self._set_preview_status("Waiting for speech text")
            self._set_status("Waiting for speech text")
            return

        self._touch_active_session(current_text)

        if current_text != self._last_text:
            self._last_text = current_text
            self._last_text_change_ms = now_ms
            self._pending_keyword_eval = True
            self._set_phase(RequestPhase.IDLE)
            if self._settings.enable_keyword_trigger:
                self._set_preview_status("Listening (streaming)...")
                self._set_status("Listening...")
            else:
                self._set_preview_status(
                    f"Listening... press {self._settings.optimize_hotkey} to optimize"
                )
                self._set_status(f"Listening (hotkey: {self._settings.optimize_hotkey})")
            return

        if not self._settings.enable_keyword_trigger:
            self._pending_keyword_eval = False
            self._set_phase(RequestPhase.IDLE)
            self._set_preview_status(f"Hotkey ready: {self._settings.optimize_hotkey}")
            return

        if not self._pending_keyword_eval:
            return

        silence_elapsed = now_ms - self._last_text_change_ms
        if silence_elapsed < self._settings.silence_ms:
            self._set_preview_status("Waiting for sentence end...")
            return

        self._pending_keyword_eval = False
        self._set_preview_status("Evaluating keyword...")

        trigger = detect_trigger_with_tail_window(
            text=current_text,
            keyword=self._settings.trigger_keyword,
            tail_window_chars=self._settings.keyword_tail_window_chars,
        )
        if not trigger.triggered:
            self._set_phase(RequestPhase.IDLE)
            self._set_preview_status(f"Say keyword: {self._settings.trigger_keyword}")
            self._set_status("Keyword not detected")
            return

        text_to_optimize = trigger.cleaned_text.strip()
        self._capture_inject_target_from_memory()
        if not self._has_valid_inject_target():
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text=text_to_optimize or current_text,
                message="No valid locked target, Enter will copy only",
                latency_ms=None,
            )
        self._show_preview_for_latest_snapshot()
        self._mark_session_keyword_detected(text_to_optimize or current_text)
        self._set_phase(RequestPhase.TRIGGERED)
        self._set_preview_status("Keyword detected.")
        self._set_status("Keyword detected")
        self._append_request_log(
            phase=RequestPhase.TRIGGERED,
            text=text_to_optimize or current_text,
            message="Keyword detected in transcript",
            latency_ms=None,
        )
        self._trigger_optimization_from_text(
            text_to_optimize,
            trigger_message="keyword",
            empty_text_message="No text before keyword",
        )

    def _trigger_optimization_from_text(
        self,
        text: str,
        trigger_message: str,
        empty_text_message: str = "No text to optimize",
    ) -> None:
        text_to_optimize = (text or "").strip()
        if not text_to_optimize:
            self._set_preview_status(empty_text_message)
            self._set_status("Empty text")
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text=text,
                message=f"{trigger_message}: empty text",
                latency_ms=None,
            )
            return

        if not self._client.configured:
            self._set_preview_status("LLM not configured. Open Settings first.")
            self._set_status("LLM not configured")
            return

        now_ms = time.monotonic() * 1000
        text_hash = hashlib.sha1(text_to_optimize.encode("utf-8")).hexdigest()
        if now_ms - self._last_request_ms < self._global_cooldown_ms:
            remaining = max(0, int(self._global_cooldown_ms - (now_ms - self._last_request_ms)))
            self._set_phase(RequestPhase.RATE_LIMITED)
            self._set_preview_status(f"Rate limited: wait {remaining} ms")
            self._set_status("Rate limited")
            self._append_request_log(
                phase=RequestPhase.RATE_LIMITED,
                text=text_to_optimize,
                message=f"Global cooldown active ({remaining} ms left)",
                latency_ms=None,
            )
            return

        if (
            text_hash == self._last_hash
            and now_ms - self._last_opt_ms < self._settings.cooldown_ms
        ):
            self._set_phase(RequestPhase.RATE_LIMITED)
            self._set_preview_status("Skipped duplicate trigger")
            self._set_status("Duplicate trigger skipped")
            self._append_request_log(
                phase=RequestPhase.RATE_LIMITED,
                text=text_to_optimize,
                message="Duplicate text cooldown active",
                latency_ms=None,
            )
            return

        if self._optimizing:
            self._set_phase(RequestPhase.WAITING)
            self._set_preview_status("Optimization already running")
            self._set_status("Busy")
            return

        self._last_request_ms = now_ms
        self._last_hash = text_hash
        self._last_opt_ms = now_ms
        self._request_started_ms = now_ms
        self._request_text_preview = self._to_preview_text(text_to_optimize)
        self._awaiting_inject = False
        self._optimized_result_text = ""
        self._stop_inject_hotkey_listener()
        self._set_phase(RequestPhase.SENT)
        self._set_preview_status("Request sent. Waiting for model...")
        self._set_status("Request sent")
        self._append_request_log(
            phase=RequestPhase.SENT,
            text=text_to_optimize,
            message=f"Request sent to model API ({trigger_message})",
            latency_ms=None,
        )
        self._run_optimization_async(text_to_optimize)

    def _run_optimization_async(self, text: str) -> None:
        self._optimizing = True
        self._set_phase(RequestPhase.WAITING)
        self._set_preview_status("Waiting for model response...")
        self._set_status("Waiting for model")
        self._append_request_log(
            phase=RequestPhase.WAITING,
            text=text,
            message="Awaiting model response",
            latency_ms=None,
        )

        def worker() -> None:
            try:
                result = self._client.optimize_text(text)
                self._root.after(0, lambda: self._on_optimize_success(result))
            except Exception as exc:
                self._root.after(0, lambda: self._on_optimize_error(str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_hotkey_pressed_from_worker(self) -> None:
        try:
            self._root.after(0, self._on_hotkey_pressed_ui)
        except Exception:
            pass

    def _on_inject_hotkey_pressed_from_worker(self) -> None:
        try:
            self._root.after(0, self._on_inject_hotkey_pressed_ui)
        except Exception:
            pass

    def _on_hotkey_pressed_ui(self) -> None:
        if not self._running or not self._settings.enable_hotkey_trigger:
            return

        snapshot = self._get_latest_snapshot()
        if snapshot is None or not snapshot.window_found:
            self._set_status("Waiting for Doubao voice window")
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text="",
                message="Hotkey pressed while Doubao window is not available",
                latency_ms=None,
            )
            return

        self._capture_inject_target_from_memory()
        text = (self._active_session_full_text or self._last_text).strip()
        if not text:
            self._set_phase(RequestPhase.IDLE)
            self._set_preview_status("Hotkey pressed but transcript is empty")
            self._set_status("No transcript text")
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text="",
                message="Hotkey pressed with empty transcript",
                latency_ms=None,
            )
            return
        if not self._has_valid_inject_target():
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text=text,
                message="No valid locked target, Enter will copy only",
                latency_ms=None,
            )

        self._show_preview_for_latest_snapshot()
        self._set_phase(RequestPhase.TRIGGERED)
        self._set_preview_status("Hotkey detected.")
        self._set_status("Hotkey detected")
        self._append_request_log(
            phase=RequestPhase.TRIGGERED,
            text=text,
            message=f"Hotkey detected ({self._settings.optimize_hotkey})",
            latency_ms=None,
        )
        self._trigger_optimization_from_text(
            text,
            trigger_message="hotkey",
            empty_text_message="No text to optimize",
        )

    def _on_inject_hotkey_pressed_ui(self) -> None:
        if not self._running or not self._awaiting_inject:
            return

        text = self._optimized_result_text.strip()
        if not text:
            self._awaiting_inject = False
            self._stop_inject_hotkey_listener()
            return

        inject_result = self._try_inject_optimized_text(text)
        target = self._inject_target
        target_label = self._format_target_label(target)
        age_ms = self._inject_target_age_ms()
        age_suffix = f", age={age_ms}ms" if age_ms is not None else ""
        latest_snapshot = self._get_latest_snapshot()
        overlay_result = OverlayCloseResult(
            attempted=False,
            method="not_attempted",
            verified=False,
            fail_reason="not_attempted",
            doubao_hwnd=0,
        )
        focus_restored_to_target = False

        self._awaiting_inject = False
        self._stop_inject_hotkey_listener()

        if inject_result.reason == InjectReason.CONFIRMED_SUCCESS:
            overlay_result = self._normalize_overlay_close_result(
                self._try_close_doubao_overlay(latest_snapshot)
            )
            focus_restored_to_target = self._ensure_focus_on_inject_target()
            if _AUTO_HIDE_PREVIEW_AFTER_INJECT:
                self._ensure_preview_hidden()
            self._set_status("Injected to target input (confirmed)")
            self._set_preview_status("Injected to target input (confirmed)")
            self._append_request_log(
                phase=RequestPhase.SUCCESS,
                text=text,
                message=(
                    f"Inject confirmed ({target_label}{age_suffix}, "
                    f"overlay_closed={overlay_result.verified}, "
                    f"overlay_method={overlay_result.method}, "
                    f"focus_restored={focus_restored_to_target})"
                ),
                latency_ms=None,
            )
            self._record_inject_detail(
                result=inject_result,
                status="confirmed_success",
                clipboard_fallback=False,
                overlay_result=overlay_result,
                focus_restored_to_target=focus_restored_to_target,
            )
            return

        if inject_result.reason == InjectReason.WINDOW_ONLY_SUCCESS:
            overlay_result = self._normalize_overlay_close_result(
                self._try_close_doubao_overlay(latest_snapshot)
            )
            focus_restored_to_target = self._ensure_focus_on_inject_target()
            if _AUTO_HIDE_PREVIEW_AFTER_INJECT:
                self._ensure_preview_hidden()
            self._set_status("Inject sent; verify target input")
            self._set_preview_status("Inject sent (window ok, control unverified)")
            self._append_request_log(
                phase=RequestPhase.SUCCESS,
                text=text,
                message=(
                    f"Inject sent (window ok, control unverified; {target_label}{age_suffix}, "
                    f"overlay_closed={overlay_result.verified}, "
                    f"overlay_method={overlay_result.method}, "
                    f"focus_restored={focus_restored_to_target})"
                ),
                latency_ms=None,
            )
            self._record_inject_detail(
                result=inject_result,
                status="window_only_success",
                clipboard_fallback=False,
                overlay_result=overlay_result,
                focus_restored_to_target=focus_restored_to_target,
            )
            return

        self._copy_to_clipboard(text)
        reason = inject_result.reason.value
        if inject_result.reason == InjectReason.NO_TARGET:
            self._set_status("No valid locked target, copied to clipboard")
            self._set_preview_status("No valid locked target. Press Ctrl+V manually.")
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text=text,
                message="Inject skipped (no valid locked target), copied to clipboard",
                latency_ms=None,
            )
        else:
            self._set_status("Inject failed, copied to clipboard")
            self._set_preview_status(f"Inject failed ({reason}). Press Ctrl+V manually.")
            self._append_request_log(
                phase=RequestPhase.ERROR,
                text=text,
                message=f"Inject failed ({reason}, {target_label}{age_suffix}), copied to clipboard",
                latency_ms=None,
            )
        self._record_inject_detail(
            result=inject_result,
            status="failed_with_clipboard_fallback",
            clipboard_fallback=True,
            overlay_result=overlay_result,
            focus_restored_to_target=focus_restored_to_target,
        )

    def _start_hotkey_listeners_if_needed(self) -> None:
        if not self._settings.enable_hotkey_trigger:
            return

        hotkey_spec = self._parse_optimize_hotkey_spec(self._settings.optimize_hotkey)
        if hotkey_spec is None:
            self._set_preview_status("Unsupported hotkey setting")
            self._set_status("Unsupported hotkey")
            self._append_request_log(
                phase=RequestPhase.ERROR,
                text="",
                message=f"Unsupported hotkey: {self._settings.optimize_hotkey}",
                latency_ms=None,
            )
            return

        label, modifiers, vk = hotkey_spec
        optimize_listener = self._create_hotkey_listener(
            hotkey_id=_HOTKEY_ID_OPTIMIZE,
            label=label,
            modifiers=modifiers,
            vk=vk,
            on_hotkey=self._on_hotkey_pressed_from_worker,
        )
        ok, message = optimize_listener.start()
        if not ok:
            self._optimize_hotkey_listener = None
            self._append_request_log(
                phase=RequestPhase.ERROR,
                text="",
                message=message,
                latency_ms=None,
            )
            return

        self._optimize_hotkey_listener = optimize_listener
        self._append_request_log(
            phase=RequestPhase.IDLE,
            text="",
            message=message,
            latency_ms=None,
        )

    def _start_inject_hotkey_listener_if_needed(self) -> None:
        if not self._awaiting_inject:
            return
        if self._inject_hotkey_listener is not None:
            return

        inject_listener = self._create_hotkey_listener(
            hotkey_id=_HOTKEY_ID_INJECT,
            label="Enter",
            modifiers=0,
            vk=_VK_RETURN,
            on_hotkey=self._on_inject_hotkey_pressed_from_worker,
        )
        inject_ok, inject_msg = inject_listener.start()
        if not inject_ok:
            self._inject_hotkey_listener = None
            self._append_request_log(
                phase=RequestPhase.ERROR,
                text=self._optimized_result_text,
                message=inject_msg,
                latency_ms=None,
            )
            return

        self._inject_hotkey_listener = inject_listener
        self._append_request_log(
            phase=RequestPhase.IDLE,
            text=self._optimized_result_text,
            message="Inject hotkey ready: Enter",
            latency_ms=None,
        )

    def _stop_hotkey_listeners(self) -> None:
        if self._optimize_hotkey_listener is not None:
            self._optimize_hotkey_listener.stop()
            self._optimize_hotkey_listener = None
        self._stop_inject_hotkey_listener()

    def _stop_inject_hotkey_listener(self) -> None:
        if self._inject_hotkey_listener is None:
            return
        self._inject_hotkey_listener.stop()
        self._inject_hotkey_listener = None

    def _restart_hotkey_listeners_if_running(self) -> None:
        if not self._running:
            return
        self._stop_hotkey_listeners()
        self._start_hotkey_listeners_if_needed()
        self._start_inject_hotkey_listener_if_needed()

    def _create_hotkey_listener(
        self,
        hotkey_id: int,
        label: str,
        modifiers: int,
        vk: int,
        on_hotkey: Callable[[], None],
    ) -> GlobalHotkeyListener:
        return GlobalHotkeyListener(
            hotkey_id=hotkey_id,
            label=label,
            modifiers=modifiers,
            vk=vk,
            on_hotkey=on_hotkey,
        )

    @staticmethod
    def _parse_optimize_hotkey_spec(raw: str) -> tuple[str, int, int] | None:
        compact = "".join((raw or "").strip().lower().split())
        if compact in {"shift+enter", "shift+return"}:
            return "Shift+Enter", _MOD_SHIFT, _VK_RETURN
        return None

    def _on_optimize_success(self, result: str) -> None:
        self._optimizing = False
        self._optimized_result_text = result or ""
        self._awaiting_inject = bool(self._optimized_result_text.strip())
        if self._awaiting_inject:
            self._start_inject_hotkey_listener_if_needed()
        else:
            self._stop_inject_hotkey_listener()
        self._preview.set_result(result)
        latency_ms = self._compute_latency_ms()
        self._set_phase(RequestPhase.SUCCESS)
        if self._awaiting_inject:
            if self._has_valid_inject_target():
                self._set_preview_status("Ready. Press Enter to inject.")
                self._set_status("Optimization ready, press Enter to inject")
            else:
                self._set_preview_status("Ready. No valid locked target, Enter copies only.")
                self._set_status("Optimization ready, Enter copies only")
        else:
            self._set_preview_status("Ready. Copy if needed.")
            self._set_status("Optimization ready")
        self._append_request_log(
            phase=RequestPhase.SUCCESS,
            text=self._request_text_preview,
            message="Model response received",
            latency_ms=latency_ms,
        )
        self._request_started_ms = 0.0

    def _on_optimize_error(self, error: str) -> None:
        self._optimizing = False
        self._optimized_result_text = ""
        self._awaiting_inject = False
        self._stop_inject_hotkey_listener()
        latency_ms = self._compute_latency_ms()
        self._set_phase(RequestPhase.ERROR)
        self._set_preview_status(f"Optimization failed: {error[:120]}")
        self._set_status(f"Optimization failed: {error[:120]}")
        self._append_request_log(
            phase=RequestPhase.ERROR,
            text=self._request_text_preview,
            message=error[:160],
            latency_ms=latency_ms,
        )
        self._request_started_ms = 0.0

    def _set_status(self, text: str) -> None:
        if text == self._last_main_status:
            return
        self._last_main_status = text
        self._status_cb(text)

    def _set_preview_status(self, text: str) -> None:
        if text == self._last_preview_status:
            return
        self._last_preview_status = text
        self._preview.set_status(text)

    def _set_phase(self, phase: RequestPhase) -> None:
        phase_name = phase.value
        if phase_name == self._last_phase:
            return
        self._last_phase = phase_name
        self._preview.set_phase(phase)

    def _ensure_preview_hidden(self) -> None:
        if self._preview_visible:
            self._preview.hide()
            self._preview_visible = False
        self._last_attached_rect = None

    def _show_preview_for_latest_snapshot(self) -> None:
        snapshot = self._get_latest_snapshot()
        if snapshot is not None and snapshot.window_visible and snapshot.rect is not None:
            self._preview.attach_to(snapshot.rect)
            self._last_attached_rect = snapshot.rect
        if not self._preview_visible:
            self._preview.show()
            self._preview_visible = True

    def _capture_inject_target_from_memory(self) -> None:
        self._inject_target = None
        hwnd = self._remembered_target_hwnd
        if hwnd <= 0 or not _win_is_window(hwnd):
            return

        age_ms = (time.monotonic() * 1000) - self._remembered_target_updated_ms
        if age_ms > _LOCKED_TARGET_TTL_MS:
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text="",
                message=f"Locked target expired ({int(age_ms)} ms), Enter will copy only",
                latency_ms=None,
            )
            return

        captured_ms = time.monotonic() * 1000
        process_id = _win_get_process_id(hwnd)
        process_name = _win_get_process_name(process_id) or self._remembered_target_process_name
        if self._is_doubao_process_name(process_name):
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text="",
                message="Remembered target rejected (process=doubao.exe)",
                latency_ms=None,
            )
            return
        title = _win_get_window_title(hwnd) or self._remembered_target_title
        class_name = _win_get_class_name(hwnd) or self._remembered_target_class_name
        self._inject_target = InjectTarget(
            hwnd=hwnd,
            title=title,
            class_name=class_name,
            process_id=process_id,
            process_name=process_name,
            captured_ms=captured_ms,
        )
        safe_title = title or "<no_title>"
        safe_process = process_name or "<unknown_process>"
        self._append_request_log(
            phase=RequestPhase.IDLE,
            text="",
            message=(
                f"Locked target selected: process={safe_process}({process_id}), "
                f'title="{safe_title}", hwnd={hwnd}'
            ),
            latency_ms=None,
        )

    def _is_ignored_hwnd(self, hwnd: int) -> bool:
        if hwnd <= 0:
            return True
        try:
            root_hwnd = int(self._root.winfo_id())
        except Exception:
            root_hwnd = 0
        if hwnd == root_hwnd:
            return True
        handle_fn = getattr(self._preview, "window_handle", None)
        preview_hwnd = int(handle_fn()) if callable(handle_fn) else 0
        return hwnd == preview_hwnd

    def _is_doubao_window_foreground(self, snapshot: DoubaoSnapshot | None) -> bool:
        hwnd = _win_get_foreground_hwnd()
        return self._is_hwnd_matching_doubao_window(hwnd, snapshot)

    def _is_hwnd_matching_doubao_window(
        self,
        hwnd: int,
        snapshot: DoubaoSnapshot | None,
    ) -> bool:
        if hwnd <= 0 or snapshot is None or not snapshot.window_found or snapshot.rect is None:
            return False
        fg_rect = _win_get_rect(hwnd)
        if fg_rect is None:
            return False
        return self._rects_similar(fg_rect, snapshot.rect) or self._rect_contains(
            fg_rect,
            snapshot.rect,
        )

    @staticmethod
    def _rects_similar(
        fg_rect: tuple[int, int, int, int],
        doubao_rect: Rect,
        tolerance: int = 20,
    ) -> bool:
        left, top, right, bottom = fg_rect
        return (
            abs(left - doubao_rect.left) <= tolerance
            and abs(top - doubao_rect.top) <= tolerance
            and abs(right - doubao_rect.right) <= tolerance
            and abs(bottom - doubao_rect.bottom) <= tolerance
        )

    @staticmethod
    def _rect_contains(
        outer_rect: tuple[int, int, int, int],
        inner_rect: Rect,
        tolerance: int = 30,
    ) -> bool:
        left, top, right, bottom = outer_rect
        return (
            left <= (inner_rect.left + tolerance)
            and top <= (inner_rect.top + tolerance)
            and right >= (inner_rect.right - tolerance)
            and bottom >= (inner_rect.bottom - tolerance)
        )

    def _try_inject_optimized_text(self, text: str) -> InjectResult:
        target = self._inject_target
        if target is None or target.hwnd <= 0:
            return InjectResult(reason=InjectReason.NO_TARGET)
        if not _win_is_window(target.hwnd):
            return InjectResult(reason=InjectReason.TARGET_CLOSED)
        if not _win_focus_window(target.hwnd):
            return InjectResult(reason=InjectReason.FOCUS_FAILED)
        self._copy_to_clipboard(text)
        time.sleep(0.03)
        if not _send_ctrl_v():
            return InjectResult(
                reason=InjectReason.SEND_KEYS_FAILED,
                window_focus_ok=True,
                keys_sent_ok=False,
                control_verified=False,
            )
        return InjectResult(
            reason=InjectReason.WINDOW_ONLY_SUCCESS,
            window_focus_ok=True,
            keys_sent_ok=True,
            control_verified=False,
        )

    def _try_close_doubao_overlay(self, snapshot: DoubaoSnapshot | None) -> OverlayCloseResult:
        if not bool(getattr(self._settings, "auto_close_overlay", True)):
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text="",
                message="Overlay close skipped (disabled by setting)",
                latency_ms=None,
            )
            return OverlayCloseResult(
                attempted=False,
                method="disabled",
                verified=False,
                fail_reason="disabled",
                doubao_hwnd=0,
            )

        valid, doubao_hwnd, reason = self._validate_doubao_overlay_target(snapshot)
        if not valid:
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text="",
                message=f"Overlay close skipped ({reason})",
                latency_ms=None,
            )
            return OverlayCloseResult(
                attempted=False,
                method="skipped",
                verified=False,
                fail_reason=reason,
                doubao_hwnd=doubao_hwnd,
            )
        if reason != "ok":
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text="",
                message=f"Overlay close target adjusted ({reason}, hwnd={doubao_hwnd})",
                latency_ms=None,
            )

        method = "esc_postmessage"
        if not _win_post_escape(doubao_hwnd):
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text="",
                message=f"Overlay close failed (post_escape_failed, hwnd={doubao_hwnd})",
                latency_ms=None,
            )
            allow_global_fallback = bool(
                getattr(self._settings, "allow_global_escape_fallback", False)
            )
            if not allow_global_fallback:
                return OverlayCloseResult(
                    attempted=True,
                    method=method,
                    verified=False,
                    fail_reason="post_escape_failed",
                    doubao_hwnd=doubao_hwnd,
                )

            method = "esc_global_fallback"
            if not _win_focus_window(doubao_hwnd) or not _send_escape_key_global():
                self._append_request_log(
                    phase=RequestPhase.IDLE,
                    text="",
                    message=f"Overlay close failed (global_fallback_failed, hwnd={doubao_hwnd})",
                    latency_ms=None,
                )
                return OverlayCloseResult(
                    attempted=True,
                    method=method,
                    verified=False,
                    fail_reason="global_fallback_failed",
                    doubao_hwnd=doubao_hwnd,
                )

        closed = self._wait_overlay_closed(doubao_hwnd)
        if closed:
            self._append_request_log(
                phase=RequestPhase.IDLE,
                text="",
                message=f"Overlay close confirmed (method={method}, hwnd={doubao_hwnd})",
                latency_ms=None,
            )
            return OverlayCloseResult(
                attempted=True,
                method=method,
                verified=True,
                fail_reason="",
                doubao_hwnd=doubao_hwnd,
            )

        self._append_request_log(
            phase=RequestPhase.IDLE,
            text="",
            message=f"Overlay close not confirmed (method={method}, hwnd={doubao_hwnd})",
            latency_ms=None,
        )
        return OverlayCloseResult(
            attempted=True,
            method=method,
            verified=False,
            fail_reason="not_confirmed",
            doubao_hwnd=doubao_hwnd,
        )

    def _validate_doubao_overlay_target(
        self,
        snapshot: DoubaoSnapshot | None,
    ) -> tuple[bool, int, str]:
        if snapshot is None:
            return False, 0, "no_snapshot"
        if not snapshot.window_found:
            return False, 0, "window_not_found"
        if snapshot.rect is None:
            return False, 0, "missing_rect"

        doubao_hwnd = int(getattr(snapshot, "window_hwnd", 0) or 0)
        if doubao_hwnd <= 0:
            return False, 0, "snapshot_no_hwnd"
        if not _win_is_window(doubao_hwnd):
            return False, doubao_hwnd, "hwnd_invalid"

        if not self._is_hwnd_matching_doubao_window(doubao_hwnd, snapshot):
            return False, doubao_hwnd, "rect_mismatch"

        process_id = _win_get_process_id(doubao_hwnd)
        process_name = _win_get_process_name(process_id)
        if not self._is_doubao_process_name(process_name):
            safe_process = process_name or "<unknown_process>"
            return False, doubao_hwnd, f"process_mismatch:{safe_process}"

        class_name = _win_get_class_name(doubao_hwnd).lower()
        if class_name and "chrome_widgetwin" not in class_name:
            promoted_hwnd, promoted_reason = self._promote_overlay_hwnd_to_toplevel(
                doubao_hwnd,
                snapshot,
            )
            if promoted_hwnd <= 0:
                return False, doubao_hwnd, f"class_mismatch:{class_name}"
            return True, promoted_hwnd, promoted_reason

        return True, doubao_hwnd, "ok"

    def _promote_overlay_hwnd_to_toplevel(
        self,
        hwnd: int,
        snapshot: DoubaoSnapshot | None,
    ) -> tuple[int, str]:
        if hwnd <= 0:
            return 0, "promote_invalid_hwnd"

        candidates: list[int] = []
        for mode in (_GA_ROOTOWNER, _GA_ROOT):
            candidate = _win_get_ancestor_hwnd(hwnd, mode)
            if candidate > 0:
                candidates.append(candidate)

        seen: set[int] = set()
        for candidate in candidates:
            if candidate in seen:
                continue
            seen.add(candidate)
            if not _win_is_window(candidate):
                continue

            process_id = _win_get_process_id(candidate)
            process_name = _win_get_process_name(process_id)
            if not self._is_doubao_process_name(process_name):
                continue

            class_name = _win_get_class_name(candidate).lower()
            if class_name and "chrome_widgetwin" not in class_name:
                continue

            if snapshot is not None and snapshot.rect is not None:
                candidate_rect = _win_get_rect(candidate)
                if candidate_rect is not None:
                    if not self._rects_similar(candidate_rect, snapshot.rect):
                        if not self._rect_contains(candidate_rect, snapshot.rect):
                            continue

            source_class = _win_get_class_name(hwnd).lower() or "<unknown_class>"
            target_class = class_name or "<unknown_class>"
            return candidate, f"promoted:{source_class}->{target_class}"

        return 0, "promote_no_candidate"

    def _wait_overlay_closed(self, hwnd: int) -> bool:
        if hwnd <= 0:
            return True
        if not _win_is_window(hwnd):
            return True
        if not _win_is_window_visible(hwnd):
            return True
        for _ in range(_OVERLAY_CLOSE_VERIFY_STEPS):
            time.sleep(_OVERLAY_CLOSE_STEP_SECONDS)
            if not _win_is_window(hwnd):
                return True
            if not _win_is_window_visible(hwnd):
                return True
        return False

    def _ensure_focus_on_inject_target(self) -> bool:
        target = self._inject_target
        if target is None or target.hwnd <= 0 or not _win_is_window(target.hwnd):
            return False
        if _win_get_foreground_hwnd() == target.hwnd:
            return True
        for _ in range(3):
            if _win_focus_window(target.hwnd):
                return True
            time.sleep(0.04)
        return _win_get_foreground_hwnd() == target.hwnd

    @staticmethod
    def _normalize_overlay_close_result(raw: object) -> OverlayCloseResult:
        if isinstance(raw, OverlayCloseResult):
            return raw
        if isinstance(raw, bool):
            return OverlayCloseResult(
                attempted=True,
                method="legacy_bool",
                verified=raw,
                fail_reason="" if raw else "legacy_false",
                doubao_hwnd=0,
            )
        return OverlayCloseResult(
            attempted=False,
            method="invalid_result",
            verified=False,
            fail_reason="invalid_result",
            doubao_hwnd=0,
        )

    def _inject_target_age_ms(self) -> int | None:
        target = self._inject_target
        if target is None or target.captured_ms <= 0:
            return None
        return int((time.monotonic() * 1000) - target.captured_ms)

    @staticmethod
    def _format_target_label(target: InjectTarget | None) -> str:
        if target is None or target.hwnd <= 0:
            return "target=none"
        title = target.title or "<no_title>"
        process_name = target.process_name or "<unknown_process>"
        class_name = target.class_name or "<unknown_class>"
        return (
            f"target=hwnd:{target.hwnd}, title=\"{title}\", "
            f"process={process_name}({target.process_id}), class={class_name}"
        )

    def _has_valid_inject_target(self) -> bool:
        target = self._inject_target
        return target is not None and target.hwnd > 0 and _win_is_window(target.hwnd)

    def _record_inject_detail(
        self,
        result: InjectResult,
        status: str,
        clipboard_fallback: bool,
        overlay_result: OverlayCloseResult | None = None,
        focus_restored_to_target: bool = False,
    ) -> None:
        target = self._inject_target
        normalized_overlay = (
            overlay_result
            if isinstance(overlay_result, OverlayCloseResult)
            else OverlayCloseResult(
                attempted=False,
                method="not_attempted",
                verified=False,
                fail_reason="not_attempted",
                doubao_hwnd=0,
            )
        )
        self._last_inject_detail = InjectDetail(
            timestamp_ms=time.time() * 1000,
            reason=result.reason.value,
            status=status,
            target_hwnd=target.hwnd if target else 0,
            target_title=target.title if target else "",
            target_class=target.class_name if target else "",
            target_pid=target.process_id if target else 0,
            target_process=target.process_name if target else "",
            target_age_ms=self._inject_target_age_ms(),
            window_focus_ok=result.window_focus_ok,
            keys_sent_ok=result.keys_sent_ok,
            control_verified=result.control_verified,
            clipboard_fallback=clipboard_fallback,
            overlay_close_attempted=normalized_overlay.attempted,
            overlay_close_method=normalized_overlay.method,
            overlay_close_verified=normalized_overlay.verified,
            overlay_close_fail_reason=normalized_overlay.fail_reason,
            focus_restored_to_target=focus_restored_to_target,
        )

    def _copy_to_clipboard(self, text: str) -> None:
        try:
            self._root.clipboard_clear()
            self._root.clipboard_append(text)
            update_fn = getattr(self._root, "update_idletasks", None)
            if callable(update_fn):
                update_fn()
        except Exception:
            pass

    def _should_reposition(self, rect: Rect) -> bool:
        old = self._last_attached_rect
        if old is None:
            return True
        return (
            abs(old.left - rect.left) >= 4
            or abs(old.top - rect.top) >= 4
            or abs(old.right - rect.right) >= 4
            or abs(old.bottom - rect.bottom) >= 4
        )

    def _start_reader_worker(self) -> None:
        if self._reader_thread is not None and self._reader_thread.is_alive():
            return
        self._reader_stop.clear()
        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()

    def _stop_reader_worker(self) -> None:
        self._reader_stop.set()
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=0.8)
        self._reader_thread = None
        with self._snapshot_lock:
            self._latest_snapshot = None

    def _reader_loop(self) -> None:
        initializer_cls = None
        if reader_module.auto is not None:
            initializer_cls = getattr(reader_module.auto, "UIAutomationInitializerInThread", None)

        if initializer_cls is not None:
            try:
                with initializer_cls():
                    self._reader_loop_core()
                return
            except Exception as exc:
                # Fall back to plain loop if initializer is unavailable on this runtime.
                print(f"[AppController] UIAutomation thread initializer failed: {exc}")

        self._reader_loop_core()

    def _reader_loop_core(self) -> None:
        while not self._reader_stop.is_set():
            snapshot = self._reader.read_snapshot()
            with self._snapshot_lock:
                self._latest_snapshot = snapshot
            wait_seconds = self._settings.reader_poll_ms / 1000.0
            self._reader_stop.wait(wait_seconds)

    def _get_latest_snapshot(self) -> DoubaoSnapshot | None:
        with self._snapshot_lock:
            return self._latest_snapshot

    def _append_request_log(
        self,
        phase: RequestPhase,
        text: str,
        message: str,
        latency_ms: int | None,
    ) -> None:
        self._request_logs.add(
            RequestLogEntry(
                timestamp_ms=time.time() * 1000,
                phase=phase,
                model=self._settings.model,
                text_preview=self._to_preview_text(text),
                latency_ms=latency_ms,
                message=message,
            )
        )

    def _compute_latency_ms(self) -> int | None:
        if self._request_started_ms <= 0:
            return None
        return int(time.monotonic() * 1000 - self._request_started_ms)

    def _touch_active_session(self, current_text: str) -> None:
        text = (current_text or "").strip()
        if not text:
            return
        if self._active_session_id is None:
            started_ms = time.time() * 1000
            self._active_session_id = str(int(started_ms))
            self._active_session_started_ms = started_ms
            self._active_session_full_text = text
            self._active_session_keyword_detected = False
            self._active_session_trigger_preview = None
            return
        self._active_session_full_text = text

    def _mark_session_keyword_detected(self, text: str) -> None:
        if self._active_session_id is None:
            return
        self._active_session_keyword_detected = True
        self._active_session_trigger_preview = self._to_preview_text(text)

    def _finalize_active_session(self, reason: str) -> None:
        if self._active_session_id is None:
            return
        self._session_logs.add(
            SessionLogEntry(
                session_id=self._active_session_id,
                started_at_ms=self._active_session_started_ms,
                ended_at_ms=time.time() * 1000,
                model=self._settings.model,
                full_text=self._active_session_full_text,
                text_len=len(self._active_session_full_text),
                final_reason=reason,
                keyword_detected=self._active_session_keyword_detected,
                trigger_text_preview=self._active_session_trigger_preview,
            )
        )
        self._active_session_id = None
        self._active_session_started_ms = 0.0
        self._active_session_full_text = ""
        self._active_session_keyword_detected = False
        self._active_session_trigger_preview = None

    @staticmethod
    def _to_preview_text(text: str) -> str:
        compact = " ".join((text or "").split())
        if len(compact) <= 60:
            return compact
        return f"{compact[:57]}..."

    @staticmethod
    def _make_client(settings: AppSettings) -> OpenAICompatibleClient:
        cfg = LLMRequestConfig(
            base_url=settings.api_base_url,
            api_key=settings.api_key,
            model=settings.model,
            system_prompt=settings.system_prompt,
            timeout_seconds=settings.timeout_seconds,
        )
        return OpenAICompatibleClient(cfg)

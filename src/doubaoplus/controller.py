from __future__ import annotations

import hashlib
import threading
import time
import tkinter as tk
from dataclasses import replace

from . import doubao_reader as reader_module
from .config import AppSettings
from .doubao_reader import DoubaoReader, DoubaoSnapshot, Rect
from .llm_client import LLMRequestConfig, OpenAICompatibleClient
from .preview_window import DockedPreviewWindow
from .trigger import detect_trigger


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
        self._stable_ticks = 0
        self._handled_for_current_text = False
        self._last_hash = ""
        self._last_opt_ms = 0.0
        self._last_main_status = ""
        self._last_preview_status = ""
        self._last_attached_rect: Rect | None = None

        self._ui_after_id: str | None = None
        self._reader_stop = threading.Event()
        self._reader_thread: threading.Thread | None = None
        self._snapshot_lock = threading.Lock()
        self._latest_snapshot: DoubaoSnapshot | None = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._set_status("Listening")
        self._start_reader_worker()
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
        self._stop_reader_worker()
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
        self._set_status("Settings applied")

    def test_settings(self, settings: AppSettings) -> tuple[bool, str]:
        temp_client = self._make_client(settings.normalized())
        return temp_client.test_connection()

    def _schedule_poll(self) -> None:
        if not self._running:
            return
        self._poll_once()
        self._ui_after_id = self._root.after(self._settings.poll_ms, self._schedule_poll)

    def _poll_once(self) -> None:
        snapshot = self._get_latest_snapshot()
        if snapshot is None:
            return

        if not snapshot.window_found:
            self._ensure_preview_hidden()
            self._set_preview_status("Waiting for Doubao voice window")
            self._set_status("Waiting for Doubao voice window")
            return

        if snapshot.window_visible and snapshot.rect is not None:
            if self._should_reposition(snapshot.rect):
                self._preview.attach_to(snapshot.rect)
                self._last_attached_rect = snapshot.rect
            if not self._preview_visible:
                self._preview.show()
                self._preview_visible = True

        current_text = (snapshot.text or "").strip()
        if not current_text:
            self._set_preview_status("Waiting for speech text")
            return

        if current_text != self._last_text:
            self._last_text = current_text
            self._stable_ticks = 0
            self._handled_for_current_text = False
            self._set_preview_status("Listening...")
            self._set_status("Listening...")
            return

        self._stable_ticks += 1
        if self._stable_ticks < self._settings.stable_ticks:
            return

        if self._handled_for_current_text:
            return

        self._handled_for_current_text = True

        trigger = detect_trigger(current_text, self._settings.trigger_keyword)
        if not trigger.triggered:
            self._set_preview_status(f"Say keyword: {self._settings.trigger_keyword}")
            self._set_status("Keyword not detected")
            return

        text_to_optimize = trigger.cleaned_text.strip()
        if not text_to_optimize:
            self._set_preview_status("No text before keyword")
            self._set_status("Empty text")
            return

        if not self._client.configured:
            self._set_preview_status("LLM not configured. Open Settings first.")
            self._set_status("LLM not configured")
            return

        text_hash = hashlib.sha1(text_to_optimize.encode("utf-8")).hexdigest()
        now_ms = time.monotonic() * 1000
        if (
            text_hash == self._last_hash
            and now_ms - self._last_opt_ms < self._settings.cooldown_ms
        ):
            self._set_preview_status("Skipped duplicate trigger")
            self._set_status("Duplicate trigger skipped")
            return

        if self._optimizing:
            self._set_preview_status("Optimization already running")
            self._set_status("Busy")
            return

        self._last_hash = text_hash
        self._last_opt_ms = now_ms
        self._run_optimization_async(text_to_optimize)

    def _run_optimization_async(self, text: str) -> None:
        self._optimizing = True
        self._set_preview_status("Optimizing...")
        self._set_status("Optimizing...")

        def worker() -> None:
            try:
                result = self._client.optimize_text(text)
                self._root.after(0, lambda: self._on_optimize_success(result))
            except Exception as exc:
                self._root.after(0, lambda: self._on_optimize_error(str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_optimize_success(self, result: str) -> None:
        self._optimizing = False
        self._preview.set_result(result)
        self._set_preview_status("Ready. Copy if needed.")
        self._set_status("Optimization ready")

    def _on_optimize_error(self, error: str) -> None:
        self._optimizing = False
        self._set_preview_status(f"Optimization failed: {error[:120]}")
        self._set_status(f"Optimization failed: {error[:120]}")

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

    def _ensure_preview_hidden(self) -> None:
        if self._preview_visible:
            self._preview.hide()
            self._preview_visible = False
        self._last_attached_rect = None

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

    @staticmethod
    def _make_client(settings: AppSettings) -> OpenAICompatibleClient:
        cfg = LLMRequestConfig(
            base_url=settings.api_base_url,
            api_key=settings.api_key,
            model=settings.model,
            timeout_seconds=settings.timeout_seconds,
        )
        return OpenAICompatibleClient(cfg)

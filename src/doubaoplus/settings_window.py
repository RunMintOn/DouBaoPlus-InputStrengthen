from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk

from .config import AppSettings


class SettingsDialog(tk.Toplevel):
    def __init__(
        self,
        root: tk.Tk,
        settings: AppSettings,
        on_save,
        on_test,
    ) -> None:
        super().__init__(root)
        self.title("DoubaoPlus Settings")
        self.resizable(False, False)
        self.transient(root)
        self.grab_set()

        self._on_save = on_save
        self._on_test = on_test

        self._status_var = tk.StringVar(value="")

        self._base_url_var = tk.StringVar(value=settings.api_base_url)
        self._api_key_var = tk.StringVar(value=settings.api_key)
        self._model_var = tk.StringVar(value=settings.model)
        self._timeout_var = tk.StringVar(value=str(settings.timeout_seconds))
        self._keyword_var = tk.StringVar(value=settings.trigger_keyword)
        self._reader_poll_var = tk.StringVar(value=str(settings.reader_poll_ms))
        self._debug_detection_var = tk.BooleanVar(value=settings.debug_detection)

        self._build_ui()

    def _build_ui(self) -> None:
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)

        self._add_field(frame, "API Base URL", self._base_url_var, row=0)
        self._add_field(frame, "API Key", self._api_key_var, row=1, secret=True)
        self._add_field(frame, "Model", self._model_var, row=2)
        self._add_field(frame, "Timeout (s)", self._timeout_var, row=3)
        self._add_field(frame, "Trigger keyword", self._keyword_var, row=4)
        self._add_field(frame, "Reader poll (ms)", self._reader_poll_var, row=5)

        debug_row = ttk.Frame(frame)
        debug_row.grid(row=6, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Checkbutton(
            debug_row,
            text="Debug window detection",
            variable=self._debug_detection_var,
        ).pack(anchor="w")

        status = ttk.Label(frame, textvariable=self._status_var)
        status.grid(row=7, column=0, columnspan=2, sticky="w", pady=(8, 0))

        btns = ttk.Frame(frame)
        btns.grid(row=8, column=0, columnspan=2, sticky="e", pady=(12, 0))

        ttk.Button(btns, text="Test", command=self._handle_test).pack(side=tk.LEFT)
        ttk.Button(btns, text="Save", command=self._handle_save).pack(side=tk.LEFT, padx=8)
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side=tk.LEFT)

    def _add_field(self, parent, label, var, row, secret=False) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        show = "*" if secret else ""
        entry = ttk.Entry(parent, textvariable=var, width=52, show=show)
        entry.grid(row=row, column=1, sticky="w", pady=4)

    def _collect_settings(self) -> AppSettings:
        timeout = _to_int(self._timeout_var.get(), fallback=30)
        reader_poll = _to_int(self._reader_poll_var.get(), fallback=180)
        return AppSettings(
            api_base_url=self._base_url_var.get(),
            api_key=self._api_key_var.get(),
            model=self._model_var.get(),
            timeout_seconds=timeout,
            trigger_keyword=self._keyword_var.get() or "括号优化",
            reader_poll_ms=reader_poll,
            debug_detection=self._debug_detection_var.get(),
        ).normalized()

    def _handle_save(self) -> None:
        settings = self._collect_settings()
        self._on_save(settings)
        self.destroy()

    def _handle_test(self) -> None:
        settings = self._collect_settings()
        self._status_var.set("Testing connection...")

        def worker() -> None:
            ok, message = self._on_test(settings)

            def done() -> None:
                self._status_var.set(message if ok else f"Failed: {message}")

            self.after(0, done)

        threading.Thread(target=worker, daemon=True).start()


def _to_int(raw: str, fallback: int) -> int:
    try:
        return int(raw)
    except ValueError:
        return fallback

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .config import AppSettings
from .controller import AppController
from .env_store import EnvStore
from .settings_window import SettingsDialog


class DoubaoPlusApp:
    def __init__(self) -> None:
        self._root = tk.Tk()
        self._root.title("DoubaoPlus")
        self._root.geometry("560x220")

        self._status_var = tk.StringVar(value="Idle")

        self._store = EnvStore()
        self._settings = self._store.load()
        self._controller = AppController(
            root=self._root,
            settings=self._settings,
            status_cb=self._set_status,
        )

        self._build_ui()
        self._controller.start()

        self._root.protocol("WM_DELETE_WINDOW", self._on_close)

    def run(self) -> None:
        self._root.mainloop()

    def _build_ui(self) -> None:
        frame = ttk.Frame(self._root, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            frame,
            text="DoubaoPlus MVP",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w")

        ttk.Label(
            frame,
            text=(
                "Flow: Doubao speech -> trigger optimize (Shift+Enter/keyword) -> "
                "model result -> press Enter to inject back"
            ),
            wraplength=520,
        ).pack(anchor="w", pady=(6, 8))

        status_row = ttk.Frame(frame)
        status_row.pack(fill=tk.X)

        ttk.Label(status_row, text="Status:").pack(side=tk.LEFT)
        ttk.Label(status_row, textvariable=self._status_var).pack(side=tk.LEFT, padx=8)

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill=tk.X, pady=(12, 0))

        ttk.Button(btn_row, text="Start", command=self._controller.start).pack(side=tk.LEFT)
        ttk.Button(btn_row, text="Stop", command=self._controller.stop).pack(side=tk.LEFT, padx=8)
        ttk.Button(btn_row, text="Settings", command=self._open_settings).pack(side=tk.LEFT)

        tips = ttk.Label(
            frame,
            text=(
                "Tip: preview appears only after trigger. "
                "After model returns, press Enter to inject result."
            ),
            foreground="#505050",
            wraplength=520,
        )
        tips.pack(anchor="w", pady=(16, 0))

    def _open_settings(self) -> None:
        SettingsDialog(
            root=self._root,
            settings=self._controller.current_settings(),
            on_save=self._save_settings,
            on_test=self._test_settings,
            on_fetch_models=self._fetch_models,
            on_get_logs=self._controller.get_request_logs,
            on_clear_logs=self._controller.clear_request_logs,
            on_get_last_inject_detail=self._controller.get_last_inject_detail,
            on_get_locked_target_summary=self._controller.get_locked_target_summary,
            on_get_session_logs=self._controller.get_session_logs,
            on_clear_session_logs=self._controller.clear_session_logs,
            on_debug_send_once=self._controller.debug_send_once,
        )

    def _save_settings(self, settings: AppSettings) -> None:
        self._store.save(settings)
        self._controller.apply_settings(settings)
        self._set_status(f"Settings saved -> {self._store.path}")

    def _test_settings(self, settings: AppSettings) -> tuple[bool, str]:
        return self._controller.test_settings(settings)

    def _fetch_models(self, settings: AppSettings) -> tuple[bool, list[str] | str]:
        return self._controller.fetch_models(settings)

    def _set_status(self, text: str) -> None:
        self._status_var.set(text)

    def _on_close(self) -> None:
        self._controller.shutdown()
        self._root.destroy()

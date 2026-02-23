from __future__ import annotations

from datetime import datetime
import threading
import tkinter as tk
from tkinter import ttk

from .config import AppSettings, DEFAULT_SYSTEM_PROMPT


class SettingsDialog(tk.Toplevel):
    def __init__(
        self,
        root: tk.Tk,
        settings: AppSettings,
        on_save,
        on_test,
        on_fetch_models,
        on_get_logs,
        on_clear_logs,
        on_get_last_inject_detail,
        on_get_locked_target_summary,
        on_get_session_logs,
        on_clear_session_logs,
        on_debug_send_once,
    ) -> None:
        super().__init__(root)
        self.title("DoubaoPlus Settings")
        self.resizable(True, True)
        self.transient(root)
        self.grab_set()

        self._on_save = on_save
        self._on_test = on_test
        self._on_fetch_models = on_fetch_models
        self._on_get_logs = on_get_logs
        self._on_clear_logs = on_clear_logs
        self._on_get_last_inject_detail = on_get_last_inject_detail
        self._on_get_locked_target_summary = on_get_locked_target_summary
        self._on_get_session_logs = on_get_session_logs
        self._on_clear_session_logs = on_clear_session_logs
        self._on_debug_send_once = on_debug_send_once

        self._status_var = tk.StringVar(value="")
        self._debug_status_var = tk.StringVar(value="Debug idle")
        self._scroll_canvas: tk.Canvas | None = None
        self._scroll_window_id: int | None = None
        self._locked_target_after_id: str | None = None

        self._base_url_var = tk.StringVar(value=settings.api_base_url)
        self._api_key_var = tk.StringVar(value=settings.api_key)
        self._model_var = tk.StringVar(value=settings.model)
        self._timeout_var = tk.StringVar(value=str(settings.timeout_seconds))
        self._keyword_var = tk.StringVar(value=settings.trigger_keyword)
        self._enable_keyword_trigger_var = tk.BooleanVar(value=settings.enable_keyword_trigger)
        self._enable_hotkey_trigger_var = tk.BooleanVar(value=settings.enable_hotkey_trigger)
        self._hotkey_var = tk.StringVar(value=settings.optimize_hotkey)
        self._silence_var = tk.StringVar(value=str(settings.silence_ms))
        self._tail_window_var = tk.StringVar(value=str(settings.keyword_tail_window_chars))
        self._reader_poll_var = tk.StringVar(value=str(settings.reader_poll_ms))
        self._debug_detection_var = tk.BooleanVar(value=settings.debug_detection)
        self._auto_close_overlay_var = tk.BooleanVar(value=settings.auto_close_overlay)
        self._allow_global_escape_fallback_var = tk.BooleanVar(
            value=settings.allow_global_escape_fallback
        )
        self._api_key_visible = False
        self._models: list[str] = [settings.model] if settings.model else []
        self._system_prompt = settings.system_prompt

        self._build_ui()
        self._set_initial_geometry()
        self._refresh_logs()
        self._refresh_session_logs()
        self._schedule_locked_target_refresh()

    def _build_ui(self) -> None:
        outer = ttk.Frame(self)
        outer.pack(fill=tk.BOTH, expand=True)

        canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        frame = ttk.Frame(canvas, padding=14)
        window_id = canvas.create_window((0, 0), window=frame, anchor="nw")
        frame.bind("<Configure>", lambda _evt: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", self._on_canvas_configure)
        canvas.bind("<MouseWheel>", self._on_mousewheel)
        canvas.bind("<Button-4>", self._on_mousewheel_linux)
        canvas.bind("<Button-5>", self._on_mousewheel_linux)

        self._scroll_canvas = canvas
        self._scroll_window_id = window_id

        self._add_field(frame, "API Base URL", self._base_url_var, row=0)

        ttk.Label(frame, text="API Key").grid(row=1, column=0, sticky="w", pady=4)
        key_row = ttk.Frame(frame)
        key_row.grid(row=1, column=1, sticky="w", pady=4)
        self._api_key_entry = ttk.Entry(
            key_row,
            textvariable=self._api_key_var,
            width=44,
            show="*",
        )
        self._api_key_entry.pack(side=tk.LEFT)
        self._key_toggle_btn = ttk.Button(
            key_row,
            text="Show",
            width=7,
            command=self._toggle_api_key_visibility,
        )
        self._key_toggle_btn.pack(side=tk.LEFT, padx=(6, 0))

        ttk.Label(frame, text="Model").grid(row=2, column=0, sticky="w", pady=4)
        model_row = ttk.Frame(frame)
        model_row.grid(row=2, column=1, sticky="w", pady=4)
        self._model_combo = ttk.Combobox(
            model_row,
            textvariable=self._model_var,
            values=self._models,
            width=44,
            state="normal",
        )
        self._model_combo.pack(side=tk.LEFT)
        self._model_combo.bind("<KeyRelease>", self._handle_model_filter)
        self._model_combo.bind("<Button-1>", self._handle_model_filter)
        ttk.Button(
            model_row,
            text="Fetch Models",
            command=self._handle_fetch_models,
        ).pack(side=tk.LEFT, padx=(6, 0))

        self._add_field(frame, "Timeout (s)", self._timeout_var, row=3)
        trigger_mode_row = ttk.Frame(frame)
        trigger_mode_row.grid(row=4, column=0, columnspan=2, sticky="we", pady=(4, 0))
        ttk.Checkbutton(
            trigger_mode_row,
            text="Enable hotkey trigger",
            variable=self._enable_hotkey_trigger_var,
        ).pack(side=tk.LEFT)
        ttk.Label(trigger_mode_row, text="Hotkey").pack(side=tk.LEFT, padx=(16, 4))
        self._hotkey_entry = ttk.Entry(trigger_mode_row, textvariable=self._hotkey_var, width=16)
        self._hotkey_entry.pack(side=tk.LEFT)
        ttk.Label(
            trigger_mode_row,
            text="(currently supports Shift+Enter)",
            foreground="#666666",
        ).pack(side=tk.LEFT, padx=(6, 0))

        keyword_mode_row = ttk.Frame(frame)
        keyword_mode_row.grid(row=5, column=0, columnspan=2, sticky="w", pady=(2, 0))
        ttk.Checkbutton(
            keyword_mode_row,
            text="Enable keyword trigger",
            variable=self._enable_keyword_trigger_var,
        ).pack(side=tk.LEFT)

        self._add_field(frame, "Trigger keyword", self._keyword_var, row=6)
        self._add_field(frame, "Silence trigger (ms)", self._silence_var, row=7)
        self._add_field(frame, "Keyword tail window", self._tail_window_var, row=8)
        self._add_field(frame, "Reader poll (ms)", self._reader_poll_var, row=9)

        debug_row = ttk.Frame(frame)
        debug_row.grid(row=10, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Checkbutton(
            debug_row,
            text="Debug window detection",
            variable=self._debug_detection_var,
        ).pack(anchor="w")

        overlay_row = ttk.Frame(frame)
        overlay_row.grid(row=11, column=0, columnspan=2, sticky="w", pady=(2, 0))
        ttk.Checkbutton(
            overlay_row,
            text="Auto close Doubao overlay after inject",
            variable=self._auto_close_overlay_var,
        ).pack(anchor="w")
        ttk.Checkbutton(
            overlay_row,
            text="Allow global ESC fallback (unsafe)",
            variable=self._allow_global_escape_fallback_var,
        ).pack(anchor="w")

        advanced = ttk.LabelFrame(frame, text="Advanced")
        advanced.grid(row=12, column=0, columnspan=2, sticky="we", pady=(10, 0))

        ttk.Label(advanced, text="System Prompt").grid(row=0, column=0, sticky="w", padx=8, pady=(8, 4))
        self._prompt_text = tk.Text(
            advanced,
            width=62,
            height=7,
            wrap=tk.WORD,
            font=("Segoe UI", 9),
        )
        self._prompt_text.grid(row=1, column=0, padx=8, pady=(0, 8))
        self._prompt_text.insert("1.0", self._system_prompt)

        adv_btn_row = ttk.Frame(advanced)
        adv_btn_row.grid(row=2, column=0, sticky="e", padx=8, pady=(0, 8))
        ttk.Button(
            adv_btn_row,
            text="Reset Default Prompt",
            command=self._reset_system_prompt,
        ).pack(side=tk.RIGHT)

        debug_box = ttk.LabelFrame(frame, text="Debug Request")
        debug_box.grid(row=13, column=0, columnspan=2, sticky="we", pady=(10, 0))
        ttk.Label(debug_box, text="Manual input").grid(row=0, column=0, sticky="w", padx=8, pady=(8, 2))
        self._debug_input = tk.Text(
            debug_box,
            width=78,
            height=4,
            wrap=tk.WORD,
            font=("Consolas", 9),
        )
        self._debug_input.grid(row=1, column=0, columnspan=2, padx=8, pady=(0, 6))

        debug_btn_row = ttk.Frame(debug_box)
        debug_btn_row.grid(row=2, column=0, columnspan=2, sticky="we", padx=8, pady=(0, 6))
        self._debug_send_btn = ttk.Button(
            debug_btn_row,
            text="Send Debug Request",
            command=self._handle_debug_send,
        )
        self._debug_send_btn.pack(side=tk.LEFT)
        ttk.Button(
            debug_btn_row,
            text="Clear Debug Output",
            command=self._clear_debug_output,
        ).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Label(debug_btn_row, textvariable=self._debug_status_var).pack(side=tk.RIGHT)

        ttk.Label(debug_box, text="Parsed output").grid(row=3, column=0, sticky="w", padx=8, pady=(0, 2))
        self._debug_parsed = tk.Text(
            debug_box,
            width=78,
            height=4,
            wrap=tk.WORD,
            font=("Consolas", 9),
        )
        self._debug_parsed.grid(row=4, column=0, columnspan=2, padx=8, pady=(0, 6))
        self._debug_parsed.configure(state=tk.DISABLED)

        ttk.Label(debug_box, text="Raw response preview").grid(row=5, column=0, sticky="w", padx=8, pady=(0, 2))
        self._debug_raw = tk.Text(
            debug_box,
            width=78,
            height=5,
            wrap=tk.WORD,
            font=("Consolas", 9),
        )
        self._debug_raw.grid(row=6, column=0, columnspan=2, padx=8, pady=(0, 8))
        self._debug_raw.configure(state=tk.DISABLED)

        logs = ttk.LabelFrame(frame, text="Request Logs")
        logs.grid(row=14, column=0, columnspan=2, sticky="we", pady=(10, 0))
        self._logs_text = tk.Text(
            logs,
            width=78,
            height=7,
            wrap=tk.WORD,
            font=("Consolas", 9),
        )
        self._logs_text.grid(row=0, column=0, columnspan=2, padx=8, pady=(8, 6))
        self._logs_text.configure(state=tk.DISABLED)
        ttk.Label(logs, text="Current Locked Target").grid(
            row=1,
            column=0,
            columnspan=2,
            sticky="w",
            padx=8,
        )
        self._locked_target_text = tk.Text(
            logs,
            width=78,
            height=2,
            wrap=tk.WORD,
            font=("Consolas", 9),
        )
        self._locked_target_text.grid(row=2, column=0, columnspan=2, padx=8, pady=(2, 6))
        self._locked_target_text.configure(state=tk.DISABLED)
        ttk.Label(logs, text="Last Inject Detail").grid(row=3, column=0, columnspan=2, sticky="w", padx=8)
        self._inject_detail_text = tk.Text(
            logs,
            width=78,
            height=5,
            wrap=tk.WORD,
            font=("Consolas", 9),
        )
        self._inject_detail_text.grid(row=4, column=0, columnspan=2, padx=8, pady=(2, 6))
        self._inject_detail_text.configure(state=tk.DISABLED)
        ttk.Button(logs, text="Refresh", command=self._refresh_logs).grid(
            row=5,
            column=0,
            sticky="w",
            padx=8,
            pady=(0, 8),
        )
        ttk.Button(logs, text="Clear Logs", command=self._clear_logs).grid(
            row=5,
            column=1,
            sticky="e",
            padx=8,
            pady=(0, 8),
        )

        session_logs = ttk.LabelFrame(frame, text="Session Logs (Full Text)")
        session_logs.grid(row=15, column=0, columnspan=2, sticky="we", pady=(10, 0))
        self._session_logs_text = tk.Text(
            session_logs,
            width=78,
            height=8,
            wrap=tk.WORD,
            font=("Consolas", 9),
        )
        self._session_logs_text.grid(row=0, column=0, columnspan=2, padx=8, pady=(8, 6))
        self._session_logs_text.configure(state=tk.DISABLED)
        ttk.Button(session_logs, text="Refresh", command=self._refresh_session_logs).grid(
            row=1,
            column=0,
            sticky="w",
            padx=8,
            pady=(0, 8),
        )
        ttk.Button(session_logs, text="Clear Session Logs", command=self._clear_session_logs).grid(
            row=1,
            column=1,
            sticky="e",
            padx=8,
            pady=(0, 8),
        )

        status = ttk.Label(frame, textvariable=self._status_var)
        status.grid(row=16, column=0, columnspan=2, sticky="w", pady=(8, 0))

        btns = ttk.Frame(frame)
        btns.grid(row=17, column=0, columnspan=2, sticky="e", pady=(12, 0))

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
        silence_ms = _to_int(self._silence_var.get(), fallback=700)
        tail_window = _to_int(self._tail_window_var.get(), fallback=20)
        reader_poll = _to_int(self._reader_poll_var.get(), fallback=180)
        prompt = self._prompt_text.get("1.0", tk.END).strip()
        return AppSettings(
            api_base_url=self._base_url_var.get(),
            api_key=self._api_key_var.get(),
            model=self._model_var.get(),
            system_prompt=prompt,
            timeout_seconds=timeout,
            trigger_keyword=self._keyword_var.get() or "括号优化",
            enable_keyword_trigger=self._enable_keyword_trigger_var.get(),
            enable_hotkey_trigger=self._enable_hotkey_trigger_var.get(),
            optimize_hotkey=self._hotkey_var.get() or "Shift+Enter",
            silence_ms=silence_ms,
            keyword_tail_window_chars=tail_window,
            reader_poll_ms=reader_poll,
            debug_detection=self._debug_detection_var.get(),
            auto_close_overlay=self._auto_close_overlay_var.get(),
            allow_global_escape_fallback=self._allow_global_escape_fallback_var.get(),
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

    def _handle_fetch_models(self) -> None:
        settings = self._collect_settings()
        if not settings.api_base_url or not settings.api_key:
            self._status_var.set("Please provide API Base URL and API Key first.")
            return

        self._status_var.set("Fetching models...")

        def worker() -> None:
            ok, payload = self._on_fetch_models(settings)

            def done() -> None:
                if not ok:
                    self._status_var.set(f"Failed to fetch models: {payload}")
                    return

                models = payload if isinstance(payload, list) else []
                self._models = models
                self._model_combo.configure(values=self._models)
                if self._models and not self._model_var.get().strip():
                    self._model_var.set(self._models[0])
                self._handle_model_filter()
                self._status_var.set(f"Loaded {len(self._models)} models.")

            self.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def _handle_model_filter(self, _event=None) -> None:
        current = self._model_var.get().strip().lower()
        if not current:
            self._model_combo.configure(values=self._models)
            return
        filtered = [model for model in self._models if current in model.lower()]
        self._model_combo.configure(values=filtered or self._models)

    def _toggle_api_key_visibility(self) -> None:
        self._api_key_visible = not self._api_key_visible
        self._api_key_entry.configure(show="" if self._api_key_visible else "*")
        self._key_toggle_btn.configure(text="Hide" if self._api_key_visible else "Show")

    def _reset_system_prompt(self) -> None:
        self._prompt_text.delete("1.0", tk.END)
        self._prompt_text.insert("1.0", DEFAULT_SYSTEM_PROMPT)

    def _refresh_logs(self) -> None:
        entries = self._on_get_logs() if self._on_get_logs else []
        lines: list[str] = []
        for entry in reversed(entries):
            timestamp_ms = float(getattr(entry, "timestamp_ms", 0))
            dt = datetime.fromtimestamp(timestamp_ms / 1000.0)
            time_text = dt.strftime("%H:%M:%S")
            phase = str(getattr(entry, "phase", "idle"))
            phase_name = phase.split(".")[-1].upper()
            model = str(getattr(entry, "model", ""))
            latency = getattr(entry, "latency_ms", None)
            latency_text = f"{latency}ms" if isinstance(latency, int) else "-"
            preview = str(getattr(entry, "text_preview", ""))
            message = str(getattr(entry, "message", ""))
            lines.append(
                f"[{time_text}] {phase_name} | model={model} | latency={latency_text}\n"
                f"  text: {preview}\n"
                f"  msg : {message}"
            )

        if not lines:
            lines.append("No request logs yet.")

        self._logs_text.configure(state=tk.NORMAL)
        self._logs_text.delete("1.0", tk.END)
        self._logs_text.insert("1.0", "\n\n".join(lines))
        self._logs_text.configure(state=tk.DISABLED)
        self._refresh_locked_target()
        self._refresh_inject_detail()

    def _clear_logs(self) -> None:
        if self._on_clear_logs:
            self._on_clear_logs()
        self._refresh_logs()
        self._status_var.set("Request logs cleared.")

    def _refresh_inject_detail(self) -> None:
        detail = self._on_get_last_inject_detail() if self._on_get_last_inject_detail else None
        if not detail:
            self._set_textbox(self._inject_detail_text, "No inject attempts yet.")
            return

        timestamp_ms = float(getattr(detail, "timestamp_ms", 0))
        dt = datetime.fromtimestamp(timestamp_ms / 1000.0)
        time_text = dt.strftime("%H:%M:%S")
        reason = str(getattr(detail, "reason", "unknown"))
        status = str(getattr(detail, "status", "unknown"))
        target_hwnd = int(getattr(detail, "target_hwnd", 0) or 0)
        target_title = str(getattr(detail, "target_title", "") or "<no_title>")
        target_class = str(getattr(detail, "target_class", "") or "<unknown_class>")
        target_pid = int(getattr(detail, "target_pid", 0) or 0)
        target_process = str(getattr(detail, "target_process", "") or "<unknown_process>")
        target_age = getattr(detail, "target_age_ms", None)
        target_age_text = f"{int(target_age)}ms" if isinstance(target_age, int) else "-"
        window_focus_ok = bool(getattr(detail, "window_focus_ok", False))
        keys_sent_ok = bool(getattr(detail, "keys_sent_ok", False))
        control_verified = bool(getattr(detail, "control_verified", False))
        clipboard_fallback = bool(getattr(detail, "clipboard_fallback", False))
        overlay_close_attempted = bool(getattr(detail, "overlay_close_attempted", False))
        overlay_close_method = str(getattr(detail, "overlay_close_method", "") or "-")
        overlay_close_verified = bool(getattr(detail, "overlay_close_verified", False))
        overlay_close_fail_reason = str(getattr(detail, "overlay_close_fail_reason", "") or "-")
        focus_restored = bool(getattr(detail, "focus_restored_to_target", False))

        lines = [
            f"[{time_text}] status={status} reason={reason}",
            (
                f"target: hwnd={target_hwnd} title=\"{target_title}\" "
                f"process={target_process}({target_pid}) class={target_class} age={target_age_text}"
            ),
            (
                f"checks: focus_ok={window_focus_ok} keys_sent_ok={keys_sent_ok} "
                f"control_verified={control_verified} clipboard_fallback={clipboard_fallback}"
            ),
            (
                f"overlay: attempted={overlay_close_attempted} "
                f"method={overlay_close_method} verified={overlay_close_verified} "
                f"fail_reason={overlay_close_fail_reason} focus_restored={focus_restored}"
            ),
        ]
        self._set_textbox(self._inject_detail_text, "\n".join(lines))

    def _refresh_locked_target(self) -> None:
        if not self._on_get_locked_target_summary:
            self._set_textbox(self._locked_target_text, "Locked target: <unavailable>")
            return
        try:
            summary = str(self._on_get_locked_target_summary() or "").strip()
        except Exception:
            summary = "Locked target: <error>"
        self._set_textbox(self._locked_target_text, summary or "Locked target: <none>")

    def _schedule_locked_target_refresh(self) -> None:
        self._refresh_locked_target()
        if not self.winfo_exists():
            return
        self._locked_target_after_id = self.after(400, self._schedule_locked_target_refresh)

    def destroy(self) -> None:
        if self._locked_target_after_id is not None:
            try:
                self.after_cancel(self._locked_target_after_id)
            except Exception:
                pass
            self._locked_target_after_id = None
        super().destroy()

    def _handle_debug_send(self) -> None:
        settings = self._collect_settings()
        prompt = self._debug_input.get("1.0", tk.END).strip()
        if not self._on_debug_send_once:
            self._debug_status_var.set("Debug callback is unavailable.")
            return
        if not prompt:
            self._debug_status_var.set("Debug input is empty.")
            return
        if not settings.api_base_url or not settings.api_key or not settings.model:
            self._debug_status_var.set("Missing API Base URL / Key / Model.")
            return

        self._debug_send_btn.configure(state=tk.DISABLED)
        self._debug_status_var.set("Sending debug request...")

        def worker() -> None:
            try:
                result = self._on_debug_send_once(settings, prompt)
            except Exception as exc:
                result = None
                err = str(exc)

                def done_error() -> None:
                    self._debug_send_btn.configure(state=tk.NORMAL)
                    self._debug_status_var.set(f"Debug failed: {err[:160]}")

                self.after(0, done_error)
                return

            def done_ok() -> None:
                self._debug_send_btn.configure(state=tk.NORMAL)
                self._render_debug_result(result)
                self._refresh_logs()
                self._refresh_session_logs()

            self.after(0, done_ok)

        threading.Thread(target=worker, daemon=True).start()

    def _render_debug_result(self, result) -> None:
        ok = bool(getattr(result, "ok", False))
        latency = int(getattr(result, "latency_ms", 0) or 0)
        model = str(getattr(result, "request_model", "") or "")
        url = str(getattr(result, "request_url", "") or "")
        parsed = str(getattr(result, "response_text", "") or "")
        raw_preview = str(getattr(result, "raw_response_preview", "") or "")
        error = str(getattr(result, "error_message", "") or "")

        if ok:
            self._debug_status_var.set(f"Debug OK ({latency} ms) | model={model}")
            self._set_textbox(self._debug_parsed, parsed or "(empty parsed text)")
        else:
            self._debug_status_var.set(f"Debug ERROR ({latency} ms) | {error[:120]}")
            self._set_textbox(self._debug_parsed, f"ERROR: {error}")

        raw_lines = [f"URL: {url}", f"Model: {model}", ""]
        if raw_preview:
            raw_lines.append(raw_preview)
        self._set_textbox(self._debug_raw, "\n".join(raw_lines))

    def _clear_debug_output(self) -> None:
        self._set_textbox(self._debug_parsed, "")
        self._set_textbox(self._debug_raw, "")
        self._debug_status_var.set("Debug output cleared.")

    def _refresh_session_logs(self) -> None:
        entries = self._on_get_session_logs() if self._on_get_session_logs else []
        lines: list[str] = []
        for entry in reversed(entries):
            started_ms = float(getattr(entry, "started_at_ms", 0))
            ended_raw = getattr(entry, "ended_at_ms", 0)
            ended_ms = float(ended_raw or 0)
            started_text = datetime.fromtimestamp(started_ms / 1000.0).strftime("%H:%M:%S")
            ended_text = datetime.fromtimestamp(ended_ms / 1000.0).strftime("%H:%M:%S")
            reason = str(getattr(entry, "final_reason", ""))
            text_len = int(getattr(entry, "text_len", 0) or 0)
            keyword_detected = bool(getattr(entry, "keyword_detected", False))
            trigger_preview = str(getattr(entry, "trigger_text_preview", "") or "-")
            full_text = str(getattr(entry, "full_text", "") or "")
            lines.append(
                f"[{started_text} -> {ended_text}] reason={reason} len={text_len} "
                f"keyword_detected={keyword_detected}\n"
                f"  trigger_preview: {trigger_preview}\n"
                f"  full_text:\n{full_text}"
            )

        if not lines:
            lines.append("No session logs yet.")

        self._set_textbox(self._session_logs_text, "\n\n".join(lines))

    def _clear_session_logs(self) -> None:
        if self._on_clear_session_logs:
            self._on_clear_session_logs()
        self._refresh_session_logs()
        self._status_var.set("Session logs cleared.")

    @staticmethod
    def _set_textbox(widget: tk.Text, text: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert("1.0", text)
        widget.configure(state=tk.DISABLED)

    def _set_initial_geometry(self) -> None:
        self.update_idletasks()
        req_w = self.winfo_reqwidth()
        req_h = self.winfo_reqheight()
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()

        width = min(max(req_w + 16, 860), max(640, screen_w - 80))
        max_height = min(screen_h - 80, max(620, int(screen_h * 0.74)))
        height = min(req_h + 16, max_height)
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _on_canvas_configure(self, event) -> None:
        if not self._scroll_canvas or self._scroll_window_id is None:
            return
        self._scroll_canvas.itemconfigure(self._scroll_window_id, width=event.width)

    def _on_mousewheel(self, event) -> None:
        if not self._scroll_canvas:
            return
        if event.delta == 0:
            return
        self._scroll_canvas.yview_scroll(int(-event.delta / 120), "units")

    def _on_mousewheel_linux(self, event) -> None:
        if not self._scroll_canvas:
            return
        if getattr(event, "num", None) == 4:
            self._scroll_canvas.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            self._scroll_canvas.yview_scroll(1, "units")


def _to_int(raw: str, fallback: int) -> int:
    try:
        return int(raw)
    except ValueError:
        return fallback

from __future__ import annotations

import ctypes
import tkinter as tk
from tkinter import ttk

from .doubao_reader import Rect


_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_APPWINDOW = 0x00040000
_SW_SHOWNOACTIVATE = 4
_SWP_NOMOVE = 0x0002
_SWP_NOSIZE = 0x0001
_SWP_NOACTIVATE = 0x0010
_HWND_TOPMOST = -1

try:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
except Exception:  # pragma: no cover - non-Windows runtime
    _user32 = None


class DockedPreviewWindow:
    def __init__(self, root: tk.Tk, width: int, height: int, gap: int) -> None:
        self._root = root
        self._width = width
        self._height = height
        self._gap = gap

        self._win = tk.Toplevel(root)
        self._win.title("DBP Preview")
        self._win.resizable(False, False)
        self._win.attributes("-topmost", True)
        self._win.protocol("WM_DELETE_WINDOW", self.hide)

        self._status_var = tk.StringVar(value="Waiting...")
        self._phase_var = tk.StringVar(value="Idle")
        self._text_var = tk.StringVar(value="")

        self._build_ui()
        self._win.update_idletasks()
        self._apply_noactivate_style()
        self.hide()

    def _build_ui(self) -> None:
        frame = ttk.Frame(self._win, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        title = ttk.Label(frame, text="Optimized Result", font=("Segoe UI", 11, "bold"))
        title.pack(anchor="w")

        phase_row = ttk.Frame(frame)
        phase_row.pack(anchor="w", pady=(4, 0))
        self._phase_dot = tk.Label(
            phase_row,
            text="o",
            font=("Segoe UI", 10, "bold"),
            fg="#808080",
        )
        self._phase_dot.pack(side=tk.LEFT)
        ttk.Label(phase_row, textvariable=self._phase_var).pack(side=tk.LEFT, padx=(6, 0))

        status = ttk.Label(frame, textvariable=self._status_var)
        status.pack(anchor="w", pady=(4, 8))

        self._text = tk.Text(
            frame,
            wrap=tk.WORD,
            width=52,
            height=12,
            font=("Segoe UI", 10),
        )
        self._text.pack(fill=tk.BOTH, expand=True)
        self._text.configure(state=tk.DISABLED)

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill=tk.X, pady=(8, 0))

        copy_btn = ttk.Button(btn_row, text="Copy", command=self.copy_text)
        copy_btn.pack(side=tk.LEFT)

        clear_btn = ttk.Button(btn_row, text="Clear", command=self.clear_result)
        clear_btn.pack(side=tk.LEFT, padx=8)

        hide_btn = ttk.Button(btn_row, text="Hide", command=self.hide)
        hide_btn.pack(side=tk.RIGHT)

    def update_dimensions(self, width: int, height: int, gap: int) -> None:
        self._width = width
        self._height = height
        self._gap = gap

    def set_status(self, text: str) -> None:
        self._status_var.set(text)

    def set_phase(self, phase: str | object) -> None:
        phase_name = str(getattr(phase, "value", phase or "idle")).lower()
        color, label = _phase_style(phase_name)
        self._phase_dot.configure(fg=color)
        self._phase_var.set(label)

    def set_result(self, text: str) -> None:
        self._text.configure(state=tk.NORMAL)
        self._text.delete("1.0", tk.END)
        self._text.insert("1.0", text)
        self._text.configure(state=tk.DISABLED)

    def clear_result(self) -> None:
        self.set_result("")
        self.set_status("Cleared")

    def copy_text(self) -> None:
        content = self._text.get("1.0", tk.END).strip()
        if not content:
            self.set_status("Nothing to copy")
            return
        self._root.clipboard_clear()
        self._root.clipboard_append(content)
        self.set_status("Copied")

    def attach_to(self, rect: Rect) -> None:
        screen_w = self._root.winfo_screenwidth()
        screen_h = self._root.winfo_screenheight()

        x = rect.right + self._gap
        y = rect.top

        if x + self._width > screen_w:
            x = rect.left - self._width - self._gap
        if x < 0:
            x = 0
        if y + self._height > screen_h:
            y = max(0, screen_h - self._height)

        self._win.geometry(f"{self._width}x{self._height}+{x}+{y}")

    def show(self) -> None:
        self._win.deiconify()
        self._win.update_idletasks()
        self._apply_noactivate_style()
        self._show_no_activate()

    def hide(self) -> None:
        self._win.withdraw()

    def window_handle(self) -> int:
        try:
            return int(self._win.winfo_id())
        except Exception:
            return 0

    def _apply_noactivate_style(self) -> None:
        if _user32 is None:
            return
        hwnd = int(self._win.winfo_id())
        if hwnd <= 0:
            return
        get_long = getattr(_user32, "GetWindowLongPtrW", None) or _user32.GetWindowLongW
        set_long = getattr(_user32, "SetWindowLongPtrW", None) or _user32.SetWindowLongW

        get_long.restype = ctypes.c_ssize_t
        get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        set_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]

        current = int(get_long(hwnd, _GWL_EXSTYLE))
        target = (current | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE) & ~_WS_EX_APPWINDOW
        if target != current:
            set_long(hwnd, _GWL_EXSTYLE, target)
            _user32.SetWindowPos(
                ctypes.c_void_p(hwnd),
                ctypes.c_void_p(_HWND_TOPMOST),
                0,
                0,
                0,
                0,
                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
            )

    def _show_no_activate(self) -> None:
        if _user32 is None:
            return
        hwnd = int(self._win.winfo_id())
        if hwnd <= 0:
            return
        _user32.ShowWindow(ctypes.c_void_p(hwnd), _SW_SHOWNOACTIVATE)


def _phase_style(phase_name: str) -> tuple[str, str]:
    styles = {
        "idle": ("#808080", "Idle"),
        "triggered": ("#2f6fed", "Triggered"),
        "sent": ("#0ea5e9", "Request sent"),
        "waiting": ("#d97706", "Waiting model"),
        "success": ("#15803d", "Completed"),
        "error": ("#dc2626", "Error"),
        "rate_limited": ("#f97316", "Rate limited"),
    }
    return styles.get(phase_name, styles["idle"])

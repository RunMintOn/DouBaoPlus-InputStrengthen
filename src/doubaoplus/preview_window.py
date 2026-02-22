from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .doubao_reader import Rect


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
        self._text_var = tk.StringVar(value="")

        self._build_ui()
        self.hide()

    def _build_ui(self) -> None:
        frame = ttk.Frame(self._win, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        title = ttk.Label(frame, text="Optimized Result", font=("Segoe UI", 11, "bold"))
        title.pack(anchor="w")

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

    def hide(self) -> None:
        self._win.withdraw()

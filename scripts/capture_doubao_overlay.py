from __future__ import annotations

import argparse
import ctypes
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    import uiautomation as auto
except Exception:
    auto = None


_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_BUTTON_HINTS = ("清空", "复制", "插入", "insert", "copy", "clear", "关闭", "close", "x", "×")
_ASR_HINTS = ("doubao-global-asr", "chrome://doubao-global-asr")


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class _WinRect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


kernel32.OpenProcess.argtypes = [ctypes.c_uint, ctypes.c_bool, ctypes.c_uint]
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.QueryFullProcessImageNameW.argtypes = [
    ctypes.c_void_p,
    ctypes.c_uint,
    ctypes.c_wchar_p,
    ctypes.POINTER(ctypes.c_ulong),
]
kernel32.QueryFullProcessImageNameW.restype = ctypes.c_bool
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
kernel32.CloseHandle.restype = ctypes.c_bool

user32.EnumWindows.argtypes = [EnumWindowsProc, ctypes.c_void_p]
user32.EnumWindows.restype = ctypes.c_bool
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
user32.IsWindowVisible.restype = ctypes.c_bool
user32.IsIconic.argtypes = [ctypes.c_void_p]
user32.IsIconic.restype = ctypes.c_bool
user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
user32.GetWindowThreadProcessId.restype = ctypes.c_uint
user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WinRect)]
user32.GetWindowRect.restype = ctypes.c_bool


@dataclass(slots=True)
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    pid: int
    process_name: str
    rect: tuple[int, int, int, int] | None
    visible: bool
    iconic: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "hwnd": self.hwnd,
            "title": self.title,
            "class": self.class_name,
            "pid": self.pid,
            "process": self.process_name,
            "rect": list(self.rect) if self.rect else None,
            "visible": self.visible,
            "iconic": self.iconic,
        }


def _win_get_title(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(1024)
    count = int(user32.GetWindowTextW(ctypes.c_void_p(hwnd), buffer, len(buffer)))
    if count <= 0:
        return ""
    return str(buffer.value or "").strip()


def _win_get_class(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    count = int(user32.GetClassNameW(ctypes.c_void_p(hwnd), buffer, len(buffer)))
    if count <= 0:
        return ""
    return str(buffer.value or "").strip()


def _win_get_pid(hwnd: int) -> int:
    pid = ctypes.c_uint(0)
    user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    return int(pid.value or 0)


def _win_get_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    rect = _WinRect()
    ok = bool(user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)))
    if not ok:
        return None
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def _proc_name(pid: int) -> str:
    if pid <= 0:
        return ""
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = ctypes.c_ulong(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        ok = bool(kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)))
        if not ok:
            return ""
        path = str(buffer.value or "").strip()
        return path.rsplit("\\", 1)[-1] if path else ""
    finally:
        kernel32.CloseHandle(handle)


def _collect_windows() -> list[WindowInfo]:
    items: list[WindowInfo] = []

    @EnumWindowsProc
    def _callback(hwnd_ptr: int, _lparam: int) -> bool:
        hwnd = int(hwnd_ptr or 0)
        if hwnd <= 0:
            return True
        visible = bool(user32.IsWindowVisible(ctypes.c_void_p(hwnd)))
        if not visible:
            return True
        pid = _win_get_pid(hwnd)
        items.append(
            WindowInfo(
                hwnd=hwnd,
                title=_win_get_title(hwnd),
                class_name=_win_get_class(hwnd),
                pid=pid,
                process_name=_proc_name(pid),
                rect=_win_get_rect(hwnd),
                visible=visible,
                iconic=bool(user32.IsIconic(ctypes.c_void_p(hwnd))),
            )
        )
        return True

    user32.EnumWindows(_callback, 0)
    return items


def _foreground_window() -> WindowInfo | None:
    hwnd = int(user32.GetForegroundWindow() or 0)
    if hwnd <= 0:
        return None
    pid = _win_get_pid(hwnd)
    return WindowInfo(
        hwnd=hwnd,
        title=_win_get_title(hwnd),
        class_name=_win_get_class(hwnd),
        pid=pid,
        process_name=_proc_name(pid),
        rect=_win_get_rect(hwnd),
        visible=bool(user32.IsWindowVisible(ctypes.c_void_p(hwnd))),
        iconic=bool(user32.IsIconic(ctypes.c_void_p(hwnd))),
    )


def _safe_children(control) -> list[Any]:
    try:
        return list(control.GetChildren())
    except Exception:
        return []


def _safe_name(control) -> str:
    try:
        return (control.Name or "").strip()
    except Exception:
        return ""


def _safe_type(control) -> int:
    try:
        return int(control.ControlType)
    except Exception:
        return -1


def _read_pattern_value(control) -> str:
    try:
        pattern = control.GetValuePattern()
        if pattern:
            value = getattr(pattern, "Value", None)
            if value:
                return str(value).strip()
    except Exception:
        return ""
    return ""


def _read_legacy_value(control) -> str:
    try:
        pattern = control.GetLegacyIAccessiblePattern()
        if pattern:
            value = getattr(pattern, "Value", None)
            if value:
                return str(value).strip()
    except Exception:
        return ""
    return ""


def _uia_inspect_window(hwnd: int) -> dict[str, Any]:
    if auto is None or hwnd <= 0:
        return {
            "available": False,
            "reason": "uiautomation_unavailable",
        }

    try:
        root = auto.ControlFromHandle(hwnd)
    except Exception as exc:
        return {
            "available": True,
            "error": f"ControlFromHandle failed: {exc}",
        }

    if root is None:
        return {
            "available": True,
            "error": "ControlFromHandle returned None",
        }

    queue: list[tuple[Any, int]] = [(root, 0)]
    seen = 0
    max_depth = 4
    max_nodes = 280
    has_document = False
    has_asr_url = False
    button_hits: set[str] = set()
    close_button = False
    insert_button = False
    longest_text = ""
    value_snippet = ""

    while queue and seen < max_nodes:
        control, depth = queue.pop(0)
        seen += 1
        name = _safe_name(control)
        low_name = name.lower()
        ctype = _safe_type(control)

        if auto is not None and ctype == auto.ControlType.DocumentControl:
            has_document = True

        for hint in _BUTTON_HINTS:
            if hint in name or hint in low_name:
                button_hits.add(hint.lower())
                if hint in {"关闭", "close", "x", "×"}:
                    close_button = True
                if hint in {"插入", "insert"}:
                    insert_button = True

        if auto is not None and ctype == auto.ControlType.TextControl and len(name) > len(longest_text):
            longest_text = name

        value = _read_pattern_value(control) or _read_legacy_value(control)
        if value:
            if not value_snippet:
                value_snippet = value[:140]
            lowered = value.lower()
            if any(h in lowered for h in _ASR_HINTS):
                has_asr_url = True

        if depth >= max_depth:
            continue
        for child in _safe_children(control):
            queue.append((child, depth + 1))

    return {
        "available": True,
        "nodes_scanned": seen,
        "has_document": has_document,
        "has_asr_url": has_asr_url,
        "button_hits": sorted(button_hits),
        "close_button": close_button,
        "insert_button": insert_button,
        "longest_text": longest_text[:220],
        "value_snippet": value_snippet,
    }


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _snapshot_signature(snapshot: dict[str, Any]) -> str:
    compact = {
        "fg": snapshot.get("foreground"),
        "doubao_windows": snapshot.get("doubao_windows"),
    }
    return json.dumps(compact, ensure_ascii=False, sort_keys=True)


def _print_snapshot(snapshot: dict[str, Any]) -> None:
    ts = snapshot["timestamp"]
    fg = snapshot["foreground"]
    doubao_windows = snapshot["doubao_windows"]

    if fg is None:
        print(f"[{ts}] fg=<none> doubao_windows={len(doubao_windows)}")
    else:
        print(
            f"[{ts}] fg=hwnd:{fg['hwnd']} process={fg['process'] or '<unknown>'} "
            f'class={fg["class"] or "<no_class>"} title="{fg["title"] or "<no_title>"}" '
            f"doubao_windows={len(doubao_windows)}"
        )

    for item in doubao_windows:
        uia = item.get("uia", {})
        buttons = ",".join(uia.get("button_hits", [])) if isinstance(uia, dict) else ""
        text = ""
        if isinstance(uia, dict):
            text = uia.get("longest_text", "")
            if len(text) > 40:
                text = text[:37] + "..."
        rect = item.get("rect")
        rect_text = ",".join(str(v) for v in rect) if rect else "None"
        print(
            f"  - hwnd:{item['hwnd']} class={item['class'] or '<no_class>'} "
            f"iconic={item['iconic']} rect={rect_text} buttons=[{buttons}] "
            f"asr_url={uia.get('has_asr_url', False) if isinstance(uia, dict) else False} "
            f'text="{text}"'
        )


def _default_output_path() -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path(".tmp") / f"doubao_overlay_capture_{stamp}.jsonl"


def run_capture(duration: float, interval: float, output: Path, process_name: str, skip_uia: bool, always: bool) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    process_key = (process_name or "Doubao.exe").strip().lower()

    print("开始抓取窗口证据...")
    print("建议你在抓取期间完成这几个动作：")
    print("1) 点击目标输入框")
    print("2) 呼出豆包语音浮窗并说一句话")
    print("3) 等优化完成后按 Enter")
    print(f"抓取时长: {duration:.1f}s, 采样间隔: {interval:.2f}s")
    print(f"输出文件: {output}")
    print("")

    end_at = time.monotonic() + duration
    last_sig = ""
    written = 0

    with output.open("w", encoding="utf-8") as fp:
        while time.monotonic() < end_at:
            fg = _foreground_window()
            windows = _collect_windows()

            doubao_windows = [w for w in windows if w.process_name.lower() == process_key]
            records: list[dict[str, Any]] = []
            for item in doubao_windows:
                row = item.to_dict()
                if not skip_uia:
                    row["uia"] = _uia_inspect_window(item.hwnd)
                records.append(row)

            snapshot = {
                "timestamp": _now_iso(),
                "foreground": fg.to_dict() if fg is not None else None,
                "doubao_windows": records,
            }
            sig = _snapshot_signature(snapshot)
            if always or sig != last_sig:
                fp.write(json.dumps(snapshot, ensure_ascii=False) + "\n")
                fp.flush()
                written += 1
                _print_snapshot(snapshot)
                last_sig = sig

            time.sleep(max(interval, 0.05))

    print("")
    print(f"抓取结束，共写入 {written} 条变化记录。")
    print(f"请把这个文件发我: {output}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture Doubao overlay/foreground evidence for debugging inject and close flow.",
    )
    parser.add_argument("--duration", type=float, default=25.0, help="Capture duration in seconds.")
    parser.add_argument("--interval", type=float, default=0.2, help="Sampling interval in seconds.")
    parser.add_argument("--process", default="Doubao.exe", help="Target process name, default Doubao.exe.")
    parser.add_argument("--output", default="", help="Output JSONL path. Default: .tmp/doubao_overlay_capture_*.jsonl")
    parser.add_argument("--skip-uia", action="store_true", help="Skip UIA scan, only collect window-level data.")
    parser.add_argument("--always", action="store_true", help="Write every sample (default writes only on change).")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out = Path(args.output).expanduser() if args.output else _default_output_path()
    if not out.is_absolute():
        out = Path(os.getcwd()) / out
    run_capture(
        duration=args.duration,
        interval=args.interval,
        output=out,
        process_name=args.process,
        skip_uia=args.skip_uia,
        always=args.always,
    )


if __name__ == "__main__":
    main()

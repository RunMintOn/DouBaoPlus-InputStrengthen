from __future__ import annotations

import os
import re
import time
from collections import deque
from dataclasses import dataclass
from typing import Any


try:
    import uiautomation as auto
except Exception:  # pragma: no cover - non-Windows environments
    auto = None


_LABELS_TO_IGNORE = {
    "清空",
    "复制",
    "插入",
    "插入(回车)",
    "insert",
    "copy",
    "clear",
}

_WINDOW_TITLE_EXCLUDES = (
    "doubaoplus",
    "doubao plus",
)

_BUTTON_LABELS = (
    "清空",
    "复制",
    "插入",
    "insert",
    "copy",
    "clear",
)

_MATCH_THRESHOLD = 10
_ASR_URL_HINTS = (
    "doubao-global-asr",
    "chrome://doubao-global-asr",
)


@dataclass(slots=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


@dataclass(slots=True)
class DoubaoSnapshot:
    window_found: bool
    window_visible: bool
    text: str
    rect: Rect | None
    window_hwnd: int = 0


@dataclass(slots=True)
class _CandidateEvaluation:
    control: Any
    score: int
    rect: Rect | None
    title: str
    has_document: bool
    has_long_text: bool
    button_hits: int
    has_asr_url: bool
    value_snippet: str


class DoubaoReader:
    def __init__(self, debug: bool = False) -> None:
        self.available = auto is not None
        self._self_pid = os.getpid()
        self._debug = debug
        self._cached_candidate = None
        self._last_full_scan_ms = 0.0

    def set_debug(self, debug: bool) -> None:
        self._debug = debug

    def read_snapshot(self) -> DoubaoSnapshot:
        if not self.available:
            return DoubaoSnapshot(False, False, "", None, 0)

        window = self._resolve_target_window()
        if window is None:
            return DoubaoSnapshot(False, False, "", None, 0)

        rect = self._extract_rect(window)
        visible = bool(rect and rect.width > 50 and rect.height > 30)
        text = self._extract_best_text(window)
        hwnd = self._extract_hwnd(window)
        return DoubaoSnapshot(True, visible, text, rect, hwnd)

    def _resolve_target_window(self):
        assert auto is not None

        if self._cached_candidate is not None:
            cached_eval = self._evaluate_candidate(self._cached_candidate)
            if cached_eval is not None and (
                cached_eval.has_asr_url or cached_eval.score >= _MATCH_THRESHOLD
            ):
                return self._cached_candidate
            self._cached_candidate = None

        now_ms = time.monotonic() * 1000
        if now_ms - self._last_full_scan_ms < 320:
            return None
        self._last_full_scan_ms = now_ms

        evaluations = self._scan_candidates()
        if not evaluations:
            return None

        evaluations.sort(key=lambda item: item.score, reverse=True)
        if self._debug:
            self._log_top_candidates(evaluations[:3])

        best = evaluations[0]
        if not best.has_asr_url and best.score < _MATCH_THRESHOLD:
            return None

        self._cached_candidate = best.control
        return best.control

    def _scan_candidates(self) -> list[_CandidateEvaluation]:
        assert auto is not None
        try:
            root = auto.GetRootControl()
            top_controls = root.GetChildren()
        except Exception:
            return []

        evaluations: list[_CandidateEvaluation] = []
        seen: set[tuple[Any, ...]] = set()

        for top in top_controls:
            for control in self._iter_controls(top, max_depth=2, max_nodes=90):
                ctype = self._safe_control_type(control)
                if ctype not in self._candidate_control_types():
                    continue
                key = self._candidate_key(control)
                if key in seen:
                    continue
                seen.add(key)
                evaluation = self._evaluate_candidate(control)
                if evaluation is not None:
                    evaluations.append(evaluation)

        return evaluations

    def _candidate_control_types(self) -> set[int]:
        assert auto is not None
        return {
            auto.ControlType.WindowControl,
            auto.ControlType.PaneControl,
            auto.ControlType.DocumentControl,
        }

    def _extract_rect(self, window) -> Rect | None:
        try:
            bound = window.BoundingRectangle
            return Rect(int(bound.left), int(bound.top), int(bound.right), int(bound.bottom))
        except Exception:
            return None

    @staticmethod
    def _extract_hwnd(window) -> int:
        try:
            raw = getattr(window, "NativeWindowHandle", 0)
            return int(raw or 0)
        except Exception:
            return 0

    def _extract_best_text(self, window) -> str:
        assert auto is not None

        best_text = ""
        best_score = -1
        for control in self._iter_controls(window, max_depth=4, max_nodes=300):
            text = self._read_control_text(control)
            if not text:
                continue
            normalized = " ".join(text.split())
            if self._contains_asr_url(normalized):
                continue
            control_type = self._safe_control_type(control)
            score = len(normalized)
            if control_type == auto.ControlType.TextControl:
                score += 1000
            elif control_type == auto.ControlType.DocumentControl:
                score += 200
            if score <= best_score:
                continue
            best_score = score
            best_text = normalized

        return self._strip_trailing_button_cluster(best_text)

    def _evaluate_candidate(self, control) -> _CandidateEvaluation | None:
        assert auto is not None
        if control is None:
            return None

        pid = self._safe_pid(control)
        if pid == self._self_pid:
            return None

        title = self._safe_name(control)
        low_title = title.lower()
        if any(ex in low_title for ex in _WINDOW_TITLE_EXCLUDES):
            return None

        rect = self._extract_rect(control)
        has_document = False
        has_long_text = False
        button_hits: set[str] = set()
        has_asr_url = False
        value_snippet = ""

        for node in self._iter_controls(control, max_depth=3, max_nodes=220):
            ctype = self._safe_control_type(node)
            if ctype == auto.ControlType.DocumentControl:
                has_document = True

            value_like = self._read_value_like(node)
            if value_like:
                if not value_snippet:
                    value_snippet = value_like[:120]
                if self._contains_asr_url(value_like):
                    has_asr_url = True

            raw_name = self._safe_name(node)
            raw_low = raw_name.lower()
            for label in _BUTTON_LABELS:
                if label in raw_name or label in raw_low:
                    button_hits.add(label)

            text = self._read_control_text(node)
            if not text:
                continue

            if self._looks_like_long_text(text):
                has_long_text = True

        score = 0
        if has_asr_url:
            score += 20
        if has_document:
            score += 8
        if has_long_text:
            score += 6
        if len(button_hits) >= 2:
            score += 5
        elif len(button_hits) == 1:
            score += 2

        if rect and 300 <= rect.width <= 1400 and 80 <= rect.height <= 500:
            score += 3

        if "豆包" in low_title or "doubao" in low_title:
            score += 2

        if rect is None or rect.width <= 10 or rect.height <= 10:
            score -= 4

        return _CandidateEvaluation(
            control=control,
            score=score,
            rect=rect,
            title=title,
            has_document=has_document,
            has_long_text=has_long_text,
            button_hits=len(button_hits),
            has_asr_url=has_asr_url,
            value_snippet=value_snippet,
        )

    def _read_control_text(self, control) -> str:
        assert auto is not None

        try:
            control_type = control.ControlType
        except Exception:
            return ""

        text = ""

        try:
            if control_type == auto.ControlType.TextControl:
                text = (control.Name or "").strip()
            elif control_type == auto.ControlType.DocumentControl:
                text = (control.Name or "").strip()
                if not text:
                    try:
                        pattern = control.GetTextPattern()
                        if pattern:
                            text = (pattern.DocumentRange.GetText(-1) or "").strip()
                    except Exception:
                        pass
        except Exception:
            return ""

        if not text:
            return ""

        low = text.lower()
        if text in _LABELS_TO_IGNORE:
            return ""
        if low in _LABELS_TO_IGNORE:
            return ""
        if len(text) < 4:
            return ""
        if self._contains_asr_url(text):
            return ""

        return text

    def _iter_controls(self, start, max_depth: int, max_nodes: int):
        queue = deque([(start, 0)])
        seen = 0

        while queue and seen < max_nodes:
            control, depth = queue.popleft()
            seen += 1
            yield control

            if depth >= max_depth:
                continue

            for child in self._safe_children(control):
                queue.append((child, depth + 1))

    @staticmethod
    def _safe_children(control) -> list[Any]:
        try:
            return list(control.GetChildren())
        except Exception:
            return []

    @staticmethod
    def _safe_name(control) -> str:
        try:
            return (control.Name or "").strip()
        except Exception:
            return ""

    @staticmethod
    def _safe_control_type(control) -> int:
        try:
            return int(control.ControlType)
        except Exception:
            return -1

    @staticmethod
    def _safe_pid(control) -> int:
        try:
            return int(getattr(control, "ProcessId", 0) or 0)
        except Exception:
            return 0

    def _read_value_like(self, control) -> str:
        value = self._read_pattern_value(control)
        if value:
            return value

        legacy_value = self._read_legacy_value(control)
        if legacy_value:
            return legacy_value

        return ""

    @staticmethod
    def _contains_asr_url(value: str) -> bool:
        lowered = value.lower()
        return any(hint in lowered for hint in _ASR_URL_HINTS)

    @staticmethod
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

    @staticmethod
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

    def _candidate_key(self, control) -> tuple[Any, ...]:
        rect = self._extract_rect(control)
        if rect is None:
            return (
                self._safe_pid(control),
                self._safe_control_type(control),
                self._safe_name(control)[:40],
            )
        return (
            self._safe_pid(control),
            self._safe_control_type(control),
            rect.left,
            rect.top,
            rect.right,
            rect.bottom,
            self._safe_name(control)[:40],
        )

    @staticmethod
    def _looks_like_long_text(text: str) -> bool:
        stripped = text.strip()
        if len(stripped) < 6:
            return False
        low = stripped.lower()
        if low in _LABELS_TO_IGNORE:
            return False
        for button in _BUTTON_LABELS:
            if stripped == button or low == button:
                return False
        return True

    @staticmethod
    def _strip_trailing_button_cluster(text: str) -> str:
        """Remove trailing UI button labels like '清空 复制 插入' from transcript text."""
        original = (text or "").strip()
        if not original:
            return ""

        sep = r"[\s,，。.!！?？:：;；\-\u3000()（）\[\]【】]*"
        label_union = "|".join(re.escape(item) for item in _BUTTON_LABELS)
        tail_label = re.compile(rf"{sep}({label_union})$")

        working = original
        labels: list[str] = []
        while True:
            match = tail_label.search(working)
            if not match:
                break
            labels.append(match.group(1).lower())
            working = working[: match.start()]

        # To reduce false positives, only remove if there are at least two button labels.
        if len(labels) < 2:
            return original

        cleaned = working.rstrip(" \t\r\n,，。.!！?？:：;；-")
        return cleaned or original

    def _log_top_candidates(self, candidates: list[_CandidateEvaluation]) -> None:
        if not candidates:
            print("[DoubaoReader] no candidate windows found")
            return

        for idx, item in enumerate(candidates, start=1):
            rect_text = "None"
            if item.rect is not None:
                rect_text = f"{item.rect.left},{item.rect.top},{item.rect.right},{item.rect.bottom}"
            print(
                f"[DoubaoReader] candidate#{idx} score={item.score} "
                f"doc={item.has_document} long_text={item.has_long_text} "
                f"buttons={item.button_hits} asr_url={item.has_asr_url} "
                f"rect={rect_text} title={item.title!r} value={item.value_snippet!r}"
            )

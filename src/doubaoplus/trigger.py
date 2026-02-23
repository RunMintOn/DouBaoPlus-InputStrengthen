from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(slots=True)
class TriggerResult:
    triggered: bool
    cleaned_text: str


def detect_trigger(text: str, keyword: str) -> TriggerResult:
    return detect_trigger_with_tail_window(text=text, keyword=keyword, tail_window_chars=20)


def detect_trigger_with_tail_window(
    text: str,
    keyword: str,
    tail_window_chars: int,
) -> TriggerResult:
    """Match keyword at sentence end first, then in a near-tail window."""
    raw = text.strip()
    if not raw:
        return TriggerResult(False, "")

    kw = keyword.strip()
    if not kw:
        return TriggerResult(False, raw)

    normalized = _strip_tail_noise(raw)
    pattern = re.compile(rf"{re.escape(kw)}$")
    matched = pattern.search(normalized)
    if matched:
        cleaned = normalized[: matched.start()].rstrip(" ，。,.!?！？;；:：")
        return TriggerResult(True, cleaned)

    window_size = max(1, tail_window_chars)
    start = max(0, len(normalized) - window_size)
    near_tail = normalized[start:]
    idx = near_tail.rfind(kw)
    if idx < 0:
        return TriggerResult(False, raw)
    suffix = near_tail[idx + len(kw) :]
    if re.search(r"[0-9A-Za-z\u4e00-\u9fff]", suffix):
        return TriggerResult(False, raw)

    match_start = start + idx
    cleaned = normalized[:match_start].rstrip(" ，。,.!?！？;；:：")
    return TriggerResult(True, cleaned)


def _strip_tail_noise(text: str) -> str:
    return re.sub(r"[\s。.!！?？,，、;；:：'\"“”‘’`~…·]+$", "", text)

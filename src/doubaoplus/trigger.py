from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(slots=True)
class TriggerResult:
    triggered: bool
    cleaned_text: str


def detect_trigger(text: str, keyword: str) -> TriggerResult:
    """Trigger only when keyword appears at the sentence end."""
    raw = text.strip()
    if not raw:
        return TriggerResult(False, "")

    kw = keyword.strip()
    if not kw:
        return TriggerResult(False, raw)

    pattern = re.compile(rf"{re.escape(kw)}\s*[。.!！?？]*\s*$")
    matched = pattern.search(raw)
    if not matched:
        return TriggerResult(False, raw)

    cleaned = raw[: matched.start()].rstrip(" ，。,.!?！？")
    return TriggerResult(True, cleaned)

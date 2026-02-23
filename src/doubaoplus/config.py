from __future__ import annotations

from dataclasses import dataclass


DEFAULT_SYSTEM_PROMPT = (
    "You are a Chinese text optimization assistant for speech transcription. "
    "Remove filler words, fix self-corrections, improve punctuation and paragraphing, "
    "keep original meaning, and output only optimized text."
)


@dataclass(slots=True)
class AppSettings:
    api_base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    timeout_seconds: int = 30
    trigger_keyword: str = "括号优化"
    enable_keyword_trigger: bool = False
    enable_hotkey_trigger: bool = True
    optimize_hotkey: str = "Shift+Enter"
    silence_ms: int = 700
    keyword_tail_window_chars: int = 20
    poll_ms: int = 250
    reader_poll_ms: int = 180
    stable_ticks: int = 3
    cooldown_ms: int = 1500
    preview_width: int = 460
    preview_height: int = 280
    preview_gap: int = 10
    debug_detection: bool = False
    auto_close_overlay: bool = True
    allow_global_escape_fallback: bool = False

    def normalized(self) -> "AppSettings":
        timeout = max(5, min(self.timeout_seconds, 120))
        silence_ms = max(250, min(self.silence_ms, 3000))
        tail_window = max(8, min(self.keyword_tail_window_chars, 80))
        poll = max(80, min(self.poll_ms, 2000))
        reader_poll = max(80, min(self.reader_poll_ms, 2000))
        stable_ticks = max(1, min(self.stable_ticks, 20))
        cooldown = max(200, min(self.cooldown_ms, 10000))
        width = max(320, min(self.preview_width, 1000))
        height = max(180, min(self.preview_height, 800))
        gap = max(0, min(self.preview_gap, 80))
        hotkey = _normalize_hotkey(self.optimize_hotkey)

        return AppSettings(
            api_base_url=self.api_base_url.strip(),
            api_key=self.api_key.strip(),
            model=self.model.strip(),
            system_prompt=(self.system_prompt or "").strip() or DEFAULT_SYSTEM_PROMPT,
            timeout_seconds=timeout,
            trigger_keyword=self.trigger_keyword.strip() or "括号优化",
            enable_keyword_trigger=bool(self.enable_keyword_trigger),
            enable_hotkey_trigger=bool(self.enable_hotkey_trigger),
            optimize_hotkey=hotkey,
            silence_ms=silence_ms,
            keyword_tail_window_chars=tail_window,
            poll_ms=poll,
            reader_poll_ms=reader_poll,
            stable_ticks=stable_ticks,
            cooldown_ms=cooldown,
            preview_width=width,
            preview_height=height,
            preview_gap=gap,
            debug_detection=bool(self.debug_detection),
            auto_close_overlay=bool(self.auto_close_overlay),
            allow_global_escape_fallback=bool(self.allow_global_escape_fallback),
        )


def _normalize_hotkey(raw: str) -> str:
    compact = "".join((raw or "").strip().lower().split())
    if compact in {"shift+enter", "shift+return"}:
        return "Shift+Enter"
    return "Shift+Enter"

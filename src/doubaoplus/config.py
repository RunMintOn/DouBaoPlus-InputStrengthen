from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class AppSettings:
    api_base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    timeout_seconds: int = 30
    trigger_keyword: str = "括号优化"
    poll_ms: int = 250
    reader_poll_ms: int = 180
    stable_ticks: int = 3
    cooldown_ms: int = 1500
    preview_width: int = 460
    preview_height: int = 280
    preview_gap: int = 10
    debug_detection: bool = False

    def normalized(self) -> "AppSettings":
        timeout = max(5, min(self.timeout_seconds, 120))
        poll = max(80, min(self.poll_ms, 2000))
        reader_poll = max(80, min(self.reader_poll_ms, 2000))
        stable_ticks = max(1, min(self.stable_ticks, 20))
        cooldown = max(200, min(self.cooldown_ms, 10000))
        width = max(320, min(self.preview_width, 1000))
        height = max(180, min(self.preview_height, 800))
        gap = max(0, min(self.preview_gap, 80))

        return AppSettings(
            api_base_url=self.api_base_url.strip(),
            api_key=self.api_key.strip(),
            model=self.model.strip(),
            timeout_seconds=timeout,
            trigger_keyword=self.trigger_keyword.strip() or "括号优化",
            poll_ms=poll,
            reader_poll_ms=reader_poll,
            stable_ticks=stable_ticks,
            cooldown_ms=cooldown,
            preview_width=width,
            preview_height=height,
            preview_gap=gap,
            debug_detection=bool(self.debug_detection),
        )

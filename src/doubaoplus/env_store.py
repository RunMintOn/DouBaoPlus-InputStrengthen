from __future__ import annotations

from pathlib import Path

from .config import AppSettings


class EnvStore:
    def __init__(self, env_path: Path | None = None) -> None:
        default_path = Path(__file__).resolve().parents[2] / ".env"
        self._path = env_path or default_path

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> AppSettings:
        if not self._path.exists():
            return AppSettings().normalized()

        defaults = AppSettings()
        values = _read_dotenv(self._path)
        settings = AppSettings(
            api_base_url=values.get("DOUBAOPLUS_API_BASE_URL") or defaults.api_base_url,
            api_key=values.get("DOUBAOPLUS_API_KEY") or "",
            model=values.get("DOUBAOPLUS_MODEL") or defaults.model,
            system_prompt=_decode_multiline(
                values.get("DOUBAOPLUS_SYSTEM_PROMPT") or defaults.system_prompt
            ),
            timeout_seconds=_safe_int(values.get("DOUBAOPLUS_TIMEOUT"), defaults.timeout_seconds),
            trigger_keyword=values.get("DOUBAOPLUS_TRIGGER_KEYWORD") or defaults.trigger_keyword,
            enable_keyword_trigger=_safe_bool(
                values.get("DOUBAOPLUS_ENABLE_KEYWORD_TRIGGER"),
                defaults.enable_keyword_trigger,
            ),
            enable_hotkey_trigger=_safe_bool(
                values.get("DOUBAOPLUS_ENABLE_HOTKEY_TRIGGER"),
                defaults.enable_hotkey_trigger,
            ),
            optimize_hotkey=values.get("DOUBAOPLUS_OPTIMIZE_HOTKEY") or defaults.optimize_hotkey,
            silence_ms=_safe_int(values.get("DOUBAOPLUS_SILENCE_MS"), defaults.silence_ms),
            keyword_tail_window_chars=_safe_int(
                values.get("DOUBAOPLUS_KEYWORD_TAIL_WINDOW_CHARS"),
                defaults.keyword_tail_window_chars,
            ),
            poll_ms=_safe_int(values.get("DOUBAOPLUS_POLL_MS"), defaults.poll_ms),
            reader_poll_ms=_safe_int(values.get("DOUBAOPLUS_READER_POLL_MS"), defaults.reader_poll_ms),
            stable_ticks=_safe_int(values.get("DOUBAOPLUS_STABLE_TICKS"), defaults.stable_ticks),
            cooldown_ms=_safe_int(values.get("DOUBAOPLUS_COOLDOWN_MS"), defaults.cooldown_ms),
            preview_width=_safe_int(values.get("DOUBAOPLUS_PREVIEW_WIDTH"), defaults.preview_width),
            preview_height=_safe_int(values.get("DOUBAOPLUS_PREVIEW_HEIGHT"), defaults.preview_height),
            preview_gap=_safe_int(values.get("DOUBAOPLUS_PREVIEW_GAP"), defaults.preview_gap),
            debug_detection=_safe_bool(
                values.get("DOUBAOPLUS_DEBUG_DETECTION"),
                defaults.debug_detection,
            ),
            auto_close_overlay=_safe_bool(
                values.get("DOUBAOPLUS_AUTO_CLOSE_OVERLAY"),
                defaults.auto_close_overlay,
            ),
            allow_global_escape_fallback=_safe_bool(
                values.get("DOUBAOPLUS_ALLOW_GLOBAL_ESCAPE_FALLBACK"),
                defaults.allow_global_escape_fallback,
            ),
        )
        return settings.normalized()

    def save(self, settings: AppSettings) -> None:
        data = settings.normalized()
        lines = [
            "# DoubaoPlus settings",
            f"DOUBAOPLUS_API_BASE_URL={_quote_if_needed(data.api_base_url)}",
            f"DOUBAOPLUS_API_KEY={_quote_if_needed(data.api_key)}",
            f"DOUBAOPLUS_MODEL={_quote_if_needed(data.model)}",
            f"DOUBAOPLUS_SYSTEM_PROMPT={_quote_if_needed(_encode_multiline(data.system_prompt))}",
            f"DOUBAOPLUS_TIMEOUT={data.timeout_seconds}",
            f"DOUBAOPLUS_TRIGGER_KEYWORD={_quote_if_needed(data.trigger_keyword)}",
            f"DOUBAOPLUS_ENABLE_KEYWORD_TRIGGER={_bool_to_str(data.enable_keyword_trigger)}",
            f"DOUBAOPLUS_ENABLE_HOTKEY_TRIGGER={_bool_to_str(data.enable_hotkey_trigger)}",
            f"DOUBAOPLUS_OPTIMIZE_HOTKEY={_quote_if_needed(data.optimize_hotkey)}",
            f"DOUBAOPLUS_SILENCE_MS={data.silence_ms}",
            f"DOUBAOPLUS_KEYWORD_TAIL_WINDOW_CHARS={data.keyword_tail_window_chars}",
            f"DOUBAOPLUS_POLL_MS={data.poll_ms}",
            f"DOUBAOPLUS_READER_POLL_MS={data.reader_poll_ms}",
            f"DOUBAOPLUS_STABLE_TICKS={data.stable_ticks}",
            f"DOUBAOPLUS_COOLDOWN_MS={data.cooldown_ms}",
            f"DOUBAOPLUS_PREVIEW_WIDTH={data.preview_width}",
            f"DOUBAOPLUS_PREVIEW_HEIGHT={data.preview_height}",
            f"DOUBAOPLUS_PREVIEW_GAP={data.preview_gap}",
            f"DOUBAOPLUS_DEBUG_DETECTION={_bool_to_str(data.debug_detection)}",
            f"DOUBAOPLUS_AUTO_CLOSE_OVERLAY={_bool_to_str(data.auto_close_overlay)}",
            f"DOUBAOPLUS_ALLOW_GLOBAL_ESCAPE_FALLBACK="
            f"{_bool_to_str(data.allow_global_escape_fallback)}",
            "",
        ]
        self._path.write_text("\n".join(lines), encoding="utf-8")


def _read_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if value.startswith('"') and value.endswith('"') and len(value) >= 2:
            value = value[1:-1]
        out[key] = value
    return out


def _safe_int(value: str | None, fallback: int) -> int:
    if value is None:
        return fallback
    try:
        return int(value)
    except ValueError:
        return fallback


def _quote_if_needed(value: str) -> str:
    if not value:
        return '""'
    if any(ch.isspace() for ch in value):
        return f'"{value}"'
    return value


def _safe_bool(value: str | None, fallback: bool) -> bool:
    if value is None:
        return fallback
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    return fallback


def _bool_to_str(value: bool) -> str:
    return "true" if value else "false"


def _encode_multiline(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n")


def _decode_multiline(value: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(value):
        ch = value[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue

        i += 1
        if i >= len(value):
            out.append("\\")
            break

        nxt = value[i]
        if nxt == "n":
            out.append("\n")
        elif nxt == "\\":
            out.append("\\")
        else:
            out.append(nxt)
        i += 1

    return "".join(out)

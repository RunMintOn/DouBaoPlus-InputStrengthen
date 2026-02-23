import shutil
from pathlib import Path
from uuid import uuid4

from src.doubaoplus.config import AppSettings, DEFAULT_SYSTEM_PROMPT
from src.doubaoplus.env_store import EnvStore


def test_load_defaults_when_file_missing() -> None:
    work_dir = _new_work_dir()
    try:
        store = EnvStore(work_dir / ".env")
        settings = store.load()
        assert settings.api_base_url == "https://api.deepseek.com/v1"
        assert settings.model == "deepseek-chat"
        assert settings.trigger_keyword == "括号优化"
        assert settings.enable_keyword_trigger is False
        assert settings.enable_hotkey_trigger is True
        assert settings.optimize_hotkey == "Shift+Enter"
        assert settings.silence_ms == 700
        assert settings.keyword_tail_window_chars == 20
        assert settings.reader_poll_ms == 180
        assert settings.debug_detection is False
        assert settings.auto_close_overlay is True
        assert settings.allow_global_escape_fallback is False
        assert settings.system_prompt == DEFAULT_SYSTEM_PROMPT
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def test_save_and_load_round_trip() -> None:
    work_dir = _new_work_dir()
    env_path = work_dir / ".env"
    store = EnvStore(env_path)

    try:
        to_save = AppSettings(
            api_base_url=" https://example.com/v1 ",
            api_key="abc123",
            model="test-model",
            system_prompt="Line1\nLine2\nLine3",
            timeout_seconds=999,  # expect normalized to 120
            trigger_keyword="优化一下",
            enable_keyword_trigger=True,
            enable_hotkey_trigger=False,
            optimize_hotkey="shift+return",  # expect normalized to Shift+Enter
            silence_ms=9999,  # expect normalized to 3000
            keyword_tail_window_chars=1,  # expect normalized to 8
            poll_ms=50,  # expect normalized to 80
            reader_poll_ms=5000,  # expect normalized to 2000
            stable_ticks=99,  # expect normalized to 20
            cooldown_ms=100,  # expect normalized to 200
            preview_width=1200,  # expect normalized to 1000
            preview_height=100,  # expect normalized to 180
            preview_gap=100,  # expect normalized to 80
            debug_detection=True,
            auto_close_overlay=False,
            allow_global_escape_fallback=True,
        )
        store.save(to_save)

        loaded = store.load()
        assert loaded.api_base_url == "https://example.com/v1"
        assert loaded.api_key == "abc123"
        assert loaded.model == "test-model"
        assert loaded.system_prompt == "Line1\nLine2\nLine3"
        assert loaded.timeout_seconds == 120
        assert loaded.enable_keyword_trigger is True
        assert loaded.enable_hotkey_trigger is False
        assert loaded.optimize_hotkey == "Shift+Enter"
        assert loaded.silence_ms == 3000
        assert loaded.keyword_tail_window_chars == 8
        assert loaded.poll_ms == 80
        assert loaded.reader_poll_ms == 2000
        assert loaded.stable_ticks == 20
        assert loaded.cooldown_ms == 200
        assert loaded.preview_width == 1000
        assert loaded.preview_height == 180
        assert loaded.preview_gap == 80
        assert loaded.debug_detection is True
        assert loaded.auto_close_overlay is False
        assert loaded.allow_global_escape_fallback is True
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def test_save_quotes_values_with_spaces() -> None:
    work_dir = _new_work_dir()
    env_path = work_dir / ".env"
    store = EnvStore(env_path)

    try:
        store.save(
            AppSettings(
                api_base_url="https://example.com/v1",
                api_key="my key",
                model="test model",
                trigger_keyword="括号 优化",
                enable_keyword_trigger=True,
                enable_hotkey_trigger=False,
                optimize_hotkey="Shift+Enter",
            )
        )

        content = env_path.read_text(encoding="utf-8")
        assert 'DOUBAOPLUS_API_KEY="my key"' in content
        assert 'DOUBAOPLUS_MODEL="test model"' in content
        assert 'DOUBAOPLUS_TRIGGER_KEYWORD="括号 优化"' in content
        assert "DOUBAOPLUS_ENABLE_KEYWORD_TRIGGER=true" in content
        assert "DOUBAOPLUS_ENABLE_HOTKEY_TRIGGER=false" in content
        assert "DOUBAOPLUS_OPTIMIZE_HOTKEY=Shift+Enter" in content
        assert "DOUBAOPLUS_SILENCE_MS=700" in content
        assert "DOUBAOPLUS_KEYWORD_TAIL_WINDOW_CHARS=20" in content
        assert "DOUBAOPLUS_DEBUG_DETECTION=false" in content
        assert "DOUBAOPLUS_AUTO_CLOSE_OVERLAY=true" in content
        assert "DOUBAOPLUS_ALLOW_GLOBAL_ESCAPE_FALLBACK=false" in content
        assert "DOUBAOPLUS_SYSTEM_PROMPT=" in content
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def test_load_partial_env_uses_instance_defaults() -> None:
    work_dir = _new_work_dir()
    env_path = work_dir / ".env"
    store = EnvStore(env_path)

    try:
        env_path.write_text(
            "\n".join(
                [
                    "DOUBAOPLUS_API_BASE_URL=https://example.com/v1",
                    "DOUBAOPLUS_API_KEY=test-key",
                    "DOUBAOPLUS_MODEL=test-model",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        loaded = store.load()
        assert loaded.api_base_url == "https://example.com/v1"
        assert loaded.api_key == "test-key"
        assert loaded.model == "test-model"
        assert loaded.enable_keyword_trigger is False
        assert loaded.enable_hotkey_trigger is True
        assert loaded.optimize_hotkey == "Shift+Enter"
        assert loaded.silence_ms == 700
        assert loaded.keyword_tail_window_chars == 20
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _new_work_dir() -> Path:
    base_dir = Path("tests/.work")
    base_dir.mkdir(parents=True, exist_ok=True)
    work_dir = base_dir / f"env_store_{uuid4().hex}"
    work_dir.mkdir()
    return work_dir

import shutil
from pathlib import Path
from uuid import uuid4

from src.doubaoplus.config import AppSettings
from src.doubaoplus.env_store import EnvStore


def test_load_defaults_when_file_missing() -> None:
    work_dir = _new_work_dir()
    try:
        store = EnvStore(work_dir / ".env")
        settings = store.load()
        assert settings.api_base_url == "https://api.deepseek.com/v1"
        assert settings.model == "deepseek-chat"
        assert settings.trigger_keyword == "括号优化"
        assert settings.reader_poll_ms == 180
        assert settings.debug_detection is False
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
            timeout_seconds=999,  # expect normalized to 120
            trigger_keyword="优化一下",
            poll_ms=50,  # expect normalized to 80
            reader_poll_ms=5000,  # expect normalized to 2000
            stable_ticks=99,  # expect normalized to 20
            cooldown_ms=100,  # expect normalized to 200
            preview_width=1200,  # expect normalized to 1000
            preview_height=100,  # expect normalized to 180
            preview_gap=100,  # expect normalized to 80
            debug_detection=True,
        )
        store.save(to_save)

        loaded = store.load()
        assert loaded.api_base_url == "https://example.com/v1"
        assert loaded.api_key == "abc123"
        assert loaded.model == "test-model"
        assert loaded.timeout_seconds == 120
        assert loaded.poll_ms == 80
        assert loaded.reader_poll_ms == 2000
        assert loaded.stable_ticks == 20
        assert loaded.cooldown_ms == 200
        assert loaded.preview_width == 1000
        assert loaded.preview_height == 180
        assert loaded.preview_gap == 80
        assert loaded.debug_detection is True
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
            )
        )

        content = env_path.read_text(encoding="utf-8")
        assert 'DOUBAOPLUS_API_KEY="my key"' in content
        assert 'DOUBAOPLUS_MODEL="test model"' in content
        assert 'DOUBAOPLUS_TRIGGER_KEYWORD="括号 优化"' in content
        assert "DOUBAOPLUS_DEBUG_DETECTION=false" in content
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _new_work_dir() -> Path:
    base_dir = Path("tests/.work")
    base_dir.mkdir(parents=True, exist_ok=True)
    work_dir = base_dir / f"env_store_{uuid4().hex}"
    work_dir.mkdir()
    return work_dir

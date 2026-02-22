from __future__ import annotations

import json
from dataclasses import dataclass

import requests


@dataclass(slots=True)
class LLMRequestConfig:
    base_url: str
    api_key: str
    model: str
    timeout_seconds: int


class OpenAICompatibleClient:
    def __init__(self, cfg: LLMRequestConfig) -> None:
        self._cfg = cfg

    @property
    def configured(self) -> bool:
        return bool(self._cfg.base_url and self._cfg.api_key and self._cfg.model)

    def optimize_text(self, text: str) -> str:
        if not self.configured:
            raise RuntimeError("LLM is not configured. Open settings and provide API values.")

        payload = {
            "model": self._cfg.model,
            "temperature": 0.1,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a Chinese text optimization assistant for speech transcription. "
                        "Remove filler words, fix self-corrections, improve punctuation and paragraphing, "
                        "keep original meaning, and output only optimized text."
                    ),
                },
                {
                    "role": "user",
                    "content": text,
                },
            ],
        }

        response = requests.post(
            self._chat_completions_url(),
            headers=self._headers(),
            json=payload,
            timeout=self._cfg.timeout_seconds,
        )
        response.raise_for_status()
        data = response.json()

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected API response: {json.dumps(data, ensure_ascii=False)[:400]}") from exc

        result = str(content).strip()
        if not result:
            raise RuntimeError("LLM returned empty text")
        return result

    def test_connection(self) -> tuple[bool, str]:
        if not self.configured:
            return False, "Missing API base URL, key, or model"

        probe_payload = {
            "model": self._cfg.model,
            "temperature": 0.0,
            "max_tokens": 8,
            "messages": [
                {"role": "system", "content": "Return exactly OK."},
                {"role": "user", "content": "ping"},
            ],
        }

        try:
            response = requests.post(
                self._chat_completions_url(),
                headers=self._headers(),
                json=probe_payload,
                timeout=self._cfg.timeout_seconds,
            )
            if response.status_code >= 400:
                snippet = response.text.strip()[:200]
                return False, f"HTTP {response.status_code}: {snippet}"
            _ = response.json()
            return True, "Connection OK"
        except requests.RequestException as exc:
            return False, f"Network error: {exc}"

    def _chat_completions_url(self) -> str:
        base = self._cfg.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._cfg.api_key}",
            "Content-Type": "application/json",
        }

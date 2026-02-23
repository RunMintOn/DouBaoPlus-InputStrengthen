from __future__ import annotations

import json
from dataclasses import dataclass
import time

import requests


@dataclass(slots=True)
class LLMRequestConfig:
    base_url: str
    api_key: str
    model: str
    system_prompt: str
    timeout_seconds: int


@dataclass(slots=True)
class DebugSendResult:
    ok: bool
    request_url: str
    request_model: str
    request_text_preview: str
    response_text: str | None
    raw_response_preview: str | None
    error_message: str | None
    latency_ms: int
    http_status: int | None = None


class OpenAICompatibleClient:
    def __init__(self, cfg: LLMRequestConfig) -> None:
        self._cfg = cfg

    @property
    def configured(self) -> bool:
        return bool(self._cfg.base_url and self._cfg.api_key and self._cfg.model)

    def optimize_text(self, text: str) -> str:
        result = self.debug_send_once(text)
        if not result.ok or not result.response_text:
            raise RuntimeError(result.error_message or "LLM request failed")
        return result.response_text

    def debug_send_once(self, text: str) -> DebugSendResult:
        req_text = (text or "").strip()
        request_url = self._chat_completions_url()
        request_model = self._cfg.model
        request_preview = _preview_text(req_text)
        started_ms = time.monotonic() * 1000

        if not self.configured:
            return DebugSendResult(
                ok=False,
                request_url=request_url,
                request_model=request_model,
                request_text_preview=request_preview,
                response_text=None,
                raw_response_preview=None,
                error_message="LLM is not configured. Open settings and provide API values.",
                latency_ms=0,
            )
        if not req_text:
            return DebugSendResult(
                ok=False,
                request_url=request_url,
                request_model=request_model,
                request_text_preview=request_preview,
                response_text=None,
                raw_response_preview=None,
                error_message="Debug text is empty",
                latency_ms=0,
            )

        payload = self._build_payload(req_text)
        try:
            response = requests.post(
                request_url,
                headers=self._headers(),
                json=payload,
                timeout=self._cfg.timeout_seconds,
            )
        except requests.RequestException as exc:
            return DebugSendResult(
                ok=False,
                request_url=request_url,
                request_model=request_model,
                request_text_preview=request_preview,
                response_text=None,
                raw_response_preview=None,
                error_message=f"Network error: {exc}",
                latency_ms=_elapsed_ms(started_ms),
            )

        raw_preview = _preview_text(_response_text(response), limit=2000)
        if response.status_code >= 400:
            return DebugSendResult(
                ok=False,
                request_url=request_url,
                request_model=request_model,
                request_text_preview=request_preview,
                response_text=None,
                raw_response_preview=raw_preview,
                error_message=f"HTTP {response.status_code}: {raw_preview}",
                latency_ms=_elapsed_ms(started_ms),
                http_status=response.status_code,
            )

        try:
            data = response.json()
        except ValueError as exc:
            return DebugSendResult(
                ok=False,
                request_url=request_url,
                request_model=request_model,
                request_text_preview=request_preview,
                response_text=None,
                raw_response_preview=raw_preview,
                error_message=f"Invalid JSON response: {exc}",
                latency_ms=_elapsed_ms(started_ms),
                http_status=response.status_code,
            )

        json_preview = _preview_text(json.dumps(data, ensure_ascii=False), limit=2000)
        try:
            parsed = self._extract_text_from_response(data)
        except RuntimeError as exc:
            return DebugSendResult(
                ok=False,
                request_url=request_url,
                request_model=request_model,
                request_text_preview=request_preview,
                response_text=None,
                raw_response_preview=json_preview,
                error_message=str(exc),
                latency_ms=_elapsed_ms(started_ms),
                http_status=response.status_code,
            )

        return DebugSendResult(
            ok=True,
            request_url=request_url,
            request_model=request_model,
            request_text_preview=request_preview,
            response_text=parsed,
            raw_response_preview=json_preview,
            error_message=None,
            latency_ms=_elapsed_ms(started_ms),
            http_status=response.status_code,
        )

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

    def list_models(self) -> tuple[bool, list[str] | str]:
        if not self._cfg.base_url or not self._cfg.api_key:
            return False, "Missing API base URL or key"

        try:
            response = requests.get(
                self._models_url(),
                headers=self._headers(),
                timeout=self._cfg.timeout_seconds,
            )
            if response.status_code >= 400:
                snippet = response.text.strip()[:240]
                return False, f"HTTP {response.status_code}: {snippet}"

            data = response.json()
        except requests.RequestException as exc:
            return False, f"Network error: {exc}"
        except ValueError as exc:
            return False, f"Invalid JSON response: {exc}"

        raw_models = data.get("data")
        if not isinstance(raw_models, list):
            return False, "Unexpected /models response: missing data list"

        models: list[str] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = item.get("id")
            if isinstance(model_id, str) and model_id.strip():
                models.append(model_id.strip())

        unique_models: list[str] = []
        seen: set[str] = set()
        for model in models:
            if model in seen:
                continue
            seen.add(model)
            unique_models.append(model)

        if not unique_models:
            return False, "No model IDs found in /models response"
        return True, unique_models

    def _chat_completions_url(self) -> str:
        base = self._base_url_root()
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def _models_url(self) -> str:
        base = self._base_url_root()
        return f"{base}/models"

    def _base_url_root(self) -> str:
        base = self._cfg.base_url.rstrip("/")
        suffix = "/chat/completions"
        if base.endswith(suffix):
            return base[: -len(suffix)]
        return base

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._cfg.api_key}",
            "Content-Type": "application/json",
        }

    def _build_payload(self, text: str) -> dict:
        return {
            "model": self._cfg.model,
            "temperature": 0.1,
            "messages": [
                {
                    "role": "system",
                    "content": self._cfg.system_prompt,
                },
                {
                    "role": "user",
                    "content": text,
                },
            ],
        }

    def _extract_text_from_response(self, data: dict) -> str:
        # OpenAI chat.completions format
        try:
            content = data["choices"][0]["message"]["content"]
            parsed = _parse_message_content(content)
            if parsed:
                return parsed
        except (KeyError, IndexError, TypeError):
            pass

        # OpenAI legacy text format
        try:
            text_value = str(data["choices"][0]["text"]).strip()
            if text_value:
                return text_value
        except (KeyError, IndexError, TypeError):
            pass

        # Responses-like format
        output_text = str(data.get("output_text", "")).strip()
        if output_text:
            return output_text
        output = data.get("output")
        if isinstance(output, list):
            chunks: list[str] = []
            for item in output:
                if not isinstance(item, dict):
                    continue
                content_list = item.get("content")
                if not isinstance(content_list, list):
                    continue
                for part in content_list:
                    if not isinstance(part, dict):
                        continue
                    text_value = str(part.get("text", "")).strip()
                    if text_value:
                        chunks.append(text_value)
            merged = "\n".join(chunks).strip()
            if merged:
                return merged

        raise RuntimeError(
            f"Unexpected API response: {json.dumps(data, ensure_ascii=False)[:400]}"
        )


def _parse_message_content(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        chunks: list[str] = []
        for item in content:
            if isinstance(item, str):
                value = item.strip()
                if value:
                    chunks.append(value)
                continue
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip()
            if text:
                chunks.append(text)
                continue
            nested = item.get("content")
            if isinstance(nested, str) and nested.strip():
                chunks.append(nested.strip())
        return "\n".join(chunks).strip()
    if isinstance(content, dict):
        text = str(content.get("text", "")).strip()
        if text:
            return text
    return ""


def _preview_text(text: str, limit: int = 120) -> str:
    compact = " ".join((text or "").split())
    if len(compact) <= limit:
        return compact
    return f"{compact[: max(0, limit - 3)]}..."


def _response_text(response: requests.Response) -> str:
    try:
        return response.text or ""
    except Exception:
        return ""


def _elapsed_ms(started_ms: float) -> int:
    return int(time.monotonic() * 1000 - started_ms)

import json
import os
from collections.abc import AsyncIterator, Sequence
from typing import Protocol

import httpx

Messages = Sequence[dict[str, str]]
DEFAULT_MODEL = os.getenv("MODEL", "qwen2.5:1.5b")
BASE_URL = os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1").rstrip("/")


class LLM(Protocol):
    def stream(self, messages: Messages) -> AsyncIterator[str]: ...


class ModelError(RuntimeError):
    pass


def connection(base_url=BASE_URL, transport=None):
    key = os.getenv("LLM_API_KEY")
    return httpx.AsyncClient(
        base_url=base_url.rstrip("/") + "/",
        headers={"Authorization": f"Bearer {key}"} if key else {},
        transport=transport,
        timeout=httpx.Timeout(300, connect=5),
        trust_env=False,
    )


class OpenAIClient:
    """One instance per completion. Share the HTTP connection pool."""

    def __init__(self, http: httpx.AsyncClient, settings: dict):
        self.http = http
        self.options = {k: settings[k] for k in ("model", "temperature", "top_p", "max_tokens")}
        self.usage = {}

    async def stream(self, messages: Messages) -> AsyncIterator[str]:
        payload = dict(
            self.options,
            messages=list(messages),
            stream=True,
            stream_options={"include_usage": True},
        )
        try:
            async with self.http.stream("POST", "chat/completions", json=payload) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        return
                    part = json.loads(data)
                    if part.get("error"):
                        raise ModelError("Сервер модели сообщил об ошибке генерации.")
                    if part.get("usage"):
                        self.usage = part["usage"]
                    for choice in part.get("choices", []):
                        text = choice.get("delta", {}).get("content")
                        if text:
                            yield text
            raise ModelError("Поток прерван до [DONE]. Повторите запрос.")
        except httpx.HTTPStatusError as exc:
            raise ModelError(f"Сервер модели вернул HTTP {exc.response.status_code}.") from exc
        except httpx.HTTPError as exc:
            raise ModelError("Нет связи с сервером модели.") from exc
        except (ValueError, TypeError, AttributeError) as exc:
            raise ModelError("Не удалось разобрать SSE от модели.") from exc


class Provider:
    def __init__(self, http):
        self.http = http

    async def models(self) -> list[str]:
        try:
            r = await self.http.get("models", timeout=5)
            r.raise_for_status()
            return [
                m["id"]
                for m in r.json()["data"]
                if "cloud" not in m["id"].lower() and not m.get("remote_host")
            ]
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ModelError("Не удалось получить список моделей.") from exc

    def client(self, settings) -> LLM:
        return OpenAIClient(self.http, settings)

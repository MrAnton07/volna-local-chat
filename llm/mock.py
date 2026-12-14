"""Deterministic, injectable model for offline tests."""

from collections.abc import AsyncIterator

from .client import DEFAULT_MODEL, Messages


class MockLLM:
    def __init__(self, chunks=("Привет", " мир!")):
        self.chunks = chunks
        self.calls = []

    async def stream(self, messages: Messages) -> AsyncIterator[str]:
        self.calls.append(list(messages))
        for chunk in self.chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


class MockProvider:
    def __init__(self, model=None):
        self.model = model or MockLLM()
        self.options = []

    async def models(self):
        return list(dict.fromkeys([DEFAULT_MODEL, "qwen3:30b-instruct"]))

    def client(self, settings):
        self.options.append(settings.copy())
        return self.model

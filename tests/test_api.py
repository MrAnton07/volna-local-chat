import asyncio
import json
import logging
import sqlite3
from pathlib import Path

import httpx
import pytest

from api.main import create_app
from api.schemas import Settings
from api.service import summarize
from llm.client import ModelError, Provider, connection
from llm.context import MARGIN, cost, count, msg, prepare
from llm.mock import MockLLM, MockProvider
from storage import Store

fixtures = [
    json.loads(line)
    for line in Path(__file__)
    .with_name("fixtures")
    .joinpath("dialogues.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
]


def events(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    result = []
    for frame in response.text.strip().split("\n\n"):
        event, data = frame.split("\n")
        result.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return result


@pytest.fixture
async def server(tmp_path):
    provider = MockProvider()
    app = create_app(tmp_path / "history.db", provider)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api,
    ):
        response = await api.post("/conversations")
        assert response.status_code == 201
        yield api, "/conversations/" + response.json()["id"], provider


async def send(api, url, question="Привет"):
    return events(await api.post(url + "/messages", json={"content": question}))


async def test_contract(server, caplog, tmp_path):
    api, url, provider = server
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    cfg = Settings(
        system="Всегда отвечай кратко", temperature=0.25, top_p=0.82, max_tokens=60
    ).model_dump()
    assert (await api.patch(url, json={"settings": cfg})).status_code == 200
    output = await send(api, url, "Первая строка\nВторая")
    assert [name for name, _ in output] == ["start", "token", "token", "done"]
    assert provider.options[0] == cfg
    assert provider.model.calls[0] == [
        msg("system", cfg["system"]),
        msg("user", "Первая строка\nВторая"),
    ]
    assert "заголовок" in provider.model.calls[1][0]["content"]
    assert output[-1][1]["title"] == "Привет мир!"
    assert output[-1][1]["ttft_ms"] >= 0
    assert output[-1][1]["tokens"] == count(cfg["model"], "Привет мир!")
    assert '"ttft_ms"' in caplog.text and '"tokens"' in caplog.text
    assert "Первая строка" not in caplog.text
    await send(api, url, "Ещё")
    assert provider.model.calls[-1][-3:] == [
        msg("user", "Первая строка\nВторая"),
        msg("assistant", "Привет мир!"),
        msg("user", "Ещё"),
    ]
    db = Store(tmp_path / "history.db")
    chat = db.get(url.split("/")[-1])
    db.close()
    assert chat["settings"] == cfg and len(chat["messages"]) == 4
    assert all(m["tokens"] > 0 and m["created_at"] for m in chat["messages"])


@pytest.mark.parametrize(
    "dialogue", fixtures, ids=[f"dialogue-{i + 1}" for i in range(len(fixtures))]
)
async def test_jsonl_roundtrip(server, dialogue):
    api, url, p = server
    await api.patch(url, json={"title": dialogue["title"]})
    history = dialogue["messages"]
    for q, a in zip(history[::2], history[1::2], strict=True):
        p.model.chunks = list(a["content"])
        result = await send(api, url, q["content"])
        assert "".join(data["text"] for kind, data in result if kind == "token") == a["content"]
    chat = (await api.get(url)).json()
    assert [msg(m["role"], m["content"]) for m in chat["messages"]] == history
    assert p.model.calls[-1][1:] == history[:-1]
    assert chat["title"] == dialogue["title"]


async def test_branch_delete_isolation(server, tmp_path):
    api, url, _ = server
    await send(api, url)
    await send(api, url, "следующий вопрос")
    parent = (await api.get(url)).json()
    assert (
        await api.post(url + "/branch", json={"message_id": parent["messages"][0]["id"]})
    ).status_code == 422
    branch = (
        await api.post(url + "/branch", json={"message_id": parent["messages"][1]["id"]})
    ).json()
    assert branch["parent_id"] == parent["id"] and len(branch["messages"]) == 2
    path = "/conversations/" + branch["id"]
    await send(api, path, "новый вопрос")
    assert (await api.get(url)).json() == parent
    assert len((await api.get("/conversations")).json()) == 2
    assert (await api.delete(url)).status_code == 204
    assert (await api.get(url)).status_code == 404
    assert len((await api.get(path)).json()["messages"]) == 4
    with sqlite3.connect(tmp_path / "history.db") as db:
        assert db.execute("SELECT COUNT(*) FROM message").fetchone()[0] == 4


async def test_summary_and_retry(server):
    api, url, p = server
    await send(api, url)
    p.model.chunks = ["Резюме ABC"]
    c = (await api.post(url + "/summarize")).json()
    assert c["summary"] == "Резюме ABC" and c["summary_count"] == 2
    p.model.chunks = ["Другой ответ"]
    assert events(await api.post(url + "/regenerate"))[-1][0] == "done"
    c = (await api.get(url)).json()
    assert c["summary"] == "" and len(c["messages"]) == 2
    assert c["messages"][-1]["variants"][0]["content"] == "Привет мир!"
    assert c["messages"][-1]["content"] == "Другой ответ"
    assert p.model.calls[-1][-1] == msg("user", "Привет")
    p.model.chunks = ["Новая сводка"]
    await api.post(url + "/summarize")
    await send(api, url, "Продолжи")
    assert "Новая сводка" in p.model.calls[-1][0]["content"]
    assert len(p.model.calls[-1]) == 2
    assert len((await api.get(url)).json()["messages"]) == 4
    assert (await api.post(url + "/title")).json()["title"] == "Новая сводка"


async def test_summary_covers_old_messages():
    provider = MockProvider(MockLLM(["Кратко"]))
    cfg = Settings().model_dump()
    chat = {
        "settings": cfg,
        "messages": [msg("user", "ПЕРВЫЙ" + " текст" * 2000), msg("assistant", "ПОСЛЕДНИЙ")],
    }
    assert await summarize(provider, chat, window=512) == "Кратко"
    calls = provider.model.calls
    assert len(calls) > 1
    assert "ПЕРВЫЙ" in calls[0][1]["content"] and "ПОСЛЕДНИЙ" in calls[-1][1]["content"]
    assert all(
        sum(cost(cfg["model"], m) for m in messages) + 512 // 5 + MARGIN <= 512
        for messages in calls
    )


def test_token_budget():
    cfg = Settings(system="Правило", max_tokens=80).model_dump()
    history = [
        msg("user", "старый вопрос " + "я " * 200),
        msg("assistant", "ответ"),
        msg("user", "вопрос"),
        msg("assistant", "ответ"),
    ]
    chat = {"settings": cfg, "messages": history}
    messages = prepare(chat, "новый", window=220)
    assert messages == [msg("system", "Правило"), *history[-2:], msg("user", "новый")]
    assert sum(cost(cfg["model"], m) for m in messages) + MARGIN + cfg["max_tokens"] <= 220
    assert len(chat["messages"]) == 4


async def test_oversized_input(server):
    api, url, p = server
    await api.patch(url, json={"settings": {"max_tokens": 8192}})
    r = await api.post(url + "/messages", json={"content": "🌈" * 11000})
    assert r.status_code == 422 and not p.model.calls


@pytest.mark.parametrize(
    "settings",
    [
        {"temperature": -1},
        {"top_p": 0},
        {"max_tokens": 0},
        {"system": "a" * 4001},
        {"unused": True},
    ],
)
async def test_validation(server, settings):
    api, url, _ = server
    assert (await api.post("/conversations", json=settings)).status_code == 422
    assert (await api.post(url + "/messages", json={"content": "  "})).status_code == 422
    assert (await api.post(url + "/regenerate")).status_code == 422


async def test_broken_stream_and_recovery(server):
    api, url, p = server
    p.model.chunks = ["неполный", ModelError("обрыв")]
    assert (await send(api, url))[-1][0] == "error"
    assert not (await api.get(url)).json()["messages"]
    p.model.chunks = ["полный"]
    assert (await send(api, url))[-1][0] == "done"
    p.model.chunks = [ModelError("ошибка")]
    assert events(await api.post(url + "/regenerate"))[-1][0] == "error"
    assert (await api.get(url)).json()["messages"][-1]["content"] == "полный"


async def test_parallel_write(server):
    api, url, p = server
    ready, release = asyncio.Event(), asyncio.Event()

    class Block:
        async def stream(self, messages):
            ready.set()
            await release.wait()
            yield "Готово"

    p.model = Block()
    first = asyncio.create_task(send(api, url))
    await asyncio.wait_for(ready.wait(), timeout=3)
    try:
        assert (await api.delete(url)).status_code == 409
        assert (await api.post(url + "/messages", json={"content": "ещё"})).status_code == 409
    finally:
        release.set()
        await first
    assert (await api.delete(url)).status_code == 204


@pytest.mark.parametrize("tag", ["qwen2.5:1.5b", "Qwen/Qwen2.5-1.5B-Instruct"])
async def test_openai_protocol_ollama_vllm(tag):
    def stub(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": tag}]})
        assert request.url.path == "/v1/chat/completions"
        body = json.loads(request.content)
        assert body["stream"] is True and body["model"] == tag and body["temperature"] == 0.45
        assert body["max_tokens"] == 52 and body["messages"] == [msg("user", "?")]
        chunks = [
            {"choices": [{"delta": {"role": "assistant"}}]},
            {"choices": [{"delta": {"content": "Готово"}}]},
            {"choices": [], "usage": {"completion_tokens": 3}},
        ]
        return httpx.Response(
            200,
            text="".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n",
        )

    async with connection("http://stub/v1", httpx.MockTransport(stub)) as client:
        provider = Provider(client)
        assert await provider.models() == [tag]
        model = provider.client(Settings(model=tag, max_tokens=52, temperature=0.45).model_dump())
        assert [x async for x in model.stream([msg("user", "?")])] == ["Готово"]
        assert model.usage["completion_tokens"] == 3


async def test_missing_done():
    async with connection(
        "http://stub/v1", httpx.MockTransport(lambda req: httpx.Response(200, text="data: {}\n"))
    ) as client:
        model = Provider(client).client(Settings().model_dump())
        with pytest.raises(ModelError):
            _ = [x async for x in model.stream([msg("user", "?")])]

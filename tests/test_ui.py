"""Run Streamlit against an in-process FastAPI app with a deterministic LLM."""

import httpx
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from api.main import create_app
from llm.mock import MockProvider


def test_ui(tmp_path, monkeypatch):
    provider = MockProvider()
    app = create_app(tmp_path / "ui.db", provider)
    base = "http://testserver"
    monkeypatch.setenv("API_URL", base)
    with TestClient(app) as client:

        def request(method, url, **kwargs):
            assert url.startswith(base + "/")
            return client.request(method, url, json=kwargs.get("json"))

        def stream(method, url, **kwargs):
            assert url.startswith(base + "/")
            return client.stream(method, url, json=kwargs.get("json"))

        monkeypatch.setattr(httpx, "request", request)
        monkeypatch.setattr(httpx, "stream", stream)
        ui = AppTest.from_file("../ui/app.py", default_timeout=15).run()

        def click(label):
            next(b for b in ui.button if b.label == label).click().run()
            assert not ui.exception and not ui.error

        assert not ui.exception
        ui.selectbox[0].select("qwen3:30b-instruct").run()
        click("Параметры")
        ui.text_area[0].set_value("Будь краток.")
        ui.slider[0].set_value(0.35)
        ui.number_input[0].set_value(120)
        click("Сохранить")
        ui.chat_input[0].set_value("Привет!").run()
        assert not ui.exception and not ui.error
        assert [m.name for m in ui.chat_message] == ["user", "assistant"]
        assert provider.options[0]["model"] == "qwen3:30b-instruct"
        assert (
            provider.options[0]["max_tokens"] == 120 and provider.options[0]["temperature"] == 0.35
        )
        assert provider.model.calls[0][0]["content"] == "Будь краток."
        click("Повторить")
        assert len(ui.chat_message) == 2
        click("Резюме")
        click("Создать ветку")
        assert len(client.get("/conversations").json()) == 2
        click("Новый диалог")
        assert len(ui.chat_message) == 0
        next(b for b in ui.button if b.label.startswith("Привет мир")).click().run()
        assert len(ui.chat_message) == 2

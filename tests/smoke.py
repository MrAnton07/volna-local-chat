"""Run against the live API, using only new temporary conversations."""

import json
import os
import sys
import time

import httpx


def stream(api, route, body=None):
    text = ""
    tokens = 0
    started = time.perf_counter()
    name = None
    with api.stream("POST", route, json=body) as r:
        r.raise_for_status()
        assert r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                assert name != "error", data
                if name == "token":
                    if tokens == 0:
                        print("first token (ms)", round((time.perf_counter() - started) * 1000))
                    tokens += 1
                    text += data["text"]
                elif name == "done":
                    print(tokens, "events", data)
                    assert data["tokens"] > 0 and data["ttft_ms"] >= 0
    assert name == "done" and text.strip()
    return text


def main():
    with httpx.Client(
        base_url=os.getenv("API_URL", "http://127.0.0.1:8000"), timeout=320, trust_env=False
    ) as api:
        config = api.get("/config").raise_for_status().json()
        model = sys.argv[1] if len(sys.argv) > 1 else config["defaults"]["model"]
        assert model in config["models"], config
        create = (
            api.post("/conversations", json={"model": model, "temperature": 0.1, "max_tokens": 160})
            .raise_for_status()
            .json()
        )
        url = "/conversations/" + create["id"]
        cleanup = [url]
        try:
            for i, question in enumerate(
                (
                    "Запомни число 47. Скажи, чётное ли оно, и почему.",
                    "Какое число я назвал? Ответь цифрами.",
                )
            ):
                result = stream(api, url + "/messages", {"content": question})
                print(result)
                chat = api.get(url).raise_for_status().json()
                assert (
                    len(chat["messages"]) == 2 * i + 2 and chat["messages"][-1]["content"] == result
                )
            assert chat["title"] != "Новый диалог"
            branch = (
                api.post(url + "/branch", json={"message_id": chat["messages"][1]["id"]})
                .raise_for_status()
                .json()
            )
            cleanup.append("/conversations/" + branch["id"])
            assert len(branch["messages"]) == 2
            stream(api, url + "/regenerate")
            after = api.get(url).json()
            assert (
                len(after["messages"]) == 4
                and after["messages"][-1]["variants"][0]["content"] == result
            )
            summarized = api.post(url + "/summarize").raise_for_status().json()
            print("summary", summarized["summary"])
            assert summarized["summary"] and summarized["summary_count"] == 4
        finally:
            for route in reversed(cleanup):
                api.delete(route).raise_for_status()


if __name__ == "__main__":
    main()

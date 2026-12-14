import json
import sqlite3

import pytest

from api.schemas import Settings
from chat import main
from storage import Store


@pytest.fixture
def legacy(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE chats (id TEXT PRIMARY KEY,title TEXT,settings TEXT,updated INTEGER);
        CREATE TABLE turns (id INTEGER PRIMARY KEY,chat_id TEXT,question TEXT,answer TEXT,
                           model TEXT,tokens INTEGER,speed REAL);
        INSERT INTO turns VALUES (1,'one','Привет','Здравствуйте','qwen2.5:1.5b',7,40.5);
        """)
        db.execute(
            "INSERT INTO chats VALUES ('one','Знакомство',?,1700000000000000000)",
            (json.dumps(Settings().model_dump()),),
        )
    return path


def test_migration_is_idempotent(legacy):
    for _ in range(2):
        store = Store(legacy)
        c = store.get("one")
        assert c["title"] == "Знакомство"
        assert len(c["messages"]) == 2 and c["messages"][1]["tokens"] == 7
        assert c["messages"][1]["speed"] == 40.5
        store.close()
    store = Store(legacy)
    store.delete(store.get("one"))
    store.close()
    store = Store(legacy)
    assert not store.list()
    store.close()


@pytest.mark.parametrize("command", ["list", "show", "export"])
@pytest.mark.parametrize("fmt", ["md", "jsonl"])
def test_cli_export(legacy, command, fmt, tmp_path):
    target = tmp_path / ("result." + fmt)
    args = ["--db", str(legacy), command]
    if command == "show":
        args.append("one")
    main([*args, "--format", fmt, "-o", str(target)])
    text = target.read_text(encoding="utf-8")
    assert "Знакомство" in text
    if fmt == "jsonl":
        assert len(text.splitlines()) == 1
        assert json.loads(text)["id"] == "one"
    if command != "list":
        assert "Здравствуйте" in text

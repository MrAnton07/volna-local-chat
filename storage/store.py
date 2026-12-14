import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, select, update
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from llm.context import count

from .models import Base, Conversation, Message, now


class Conflict(Exception):
    pass


def fields(obj):
    return {col.name: getattr(obj, col.name) for col in obj.__table__.columns}


def configure(db, _):
    # SQLite ignores foreign_keys inside a transaction, including implicit BEGIN.
    db.autocommit = True
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=5000")
    finally:
        db.autocommit = False


class Store:
    def __init__(self, path):
        path = Path(path).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(
            URL.create("sqlite", database=str(path)),
            connect_args={"check_same_thread": False, "autocommit": False},
        )
        event.listen(self.engine, "connect", configure)
        Base.metadata.create_all(self.engine)
        self.migrate()

    def migrate(self):
        """One-time, transactional import from the original chats/turns schema."""
        if not {"chats", "turns"}.issubset(inspect(self.engine).get_table_names()):
            return
        with self.engine.begin() as conn:
            if conn.exec_driver_sql("PRAGMA user_version").scalar() >= 2:
                return
            for row in conn.exec_driver_sql("SELECT * FROM chats").mappings():
                stamp = datetime.fromtimestamp(row["updated"] / 1e9, UTC).isoformat()
                conn.execute(
                    Conversation.__table__.insert(),
                    {
                        "id": row["id"],
                        "title": row["title"],
                        "settings": json.loads(row["settings"]),
                        "created_at": stamp,
                        "updated_at": stamp,
                    },
                )
                turns = conn.exec_driver_sql(
                    "SELECT * FROM turns WHERE chat_id=? ORDER BY id", (row["id"],)
                ).mappings()
                for t in turns:
                    for role, value in (("user", t["question"]), ("assistant", t["answer"])):
                        conn.execute(
                            Message.__table__.insert(),
                            {
                                "conversation_id": row["id"],
                                "role": role,
                                "content": value,
                                "model": t["model"],
                                "created_at": stamp,
                                "tokens": (t["tokens"] if role == "assistant" else None)
                                or count(t["model"], value),
                                "speed": t["speed"] if role == "assistant" else None,
                            },
                        )
            conn.exec_driver_sql("PRAGMA user_version=2")

    def close(self):
        self.engine.dispose()

    def list(self):
        with Session(self.engine) as s:
            rows = s.execute(
                select(
                    Conversation.id,
                    Conversation.title,
                    Conversation.updated_at,
                    Conversation.parent_id,
                ).order_by(Conversation.updated_at.desc())
            )
            return [dict(row) for row in rows.mappings()]

    def get(self, key):
        with Session(self.engine) as s:
            c = s.get(Conversation, key)
            if c is None:
                return None
            rows = s.scalars(
                select(Message).where(Message.conversation_id == key).order_by(Message.id)
            )
            return {**fields(c), "messages": [fields(m) for m in rows]}

    def create(self, settings, title="Новый диалог", parent=None, history=()):
        with Session(self.engine) as s, s.begin():
            c = Conversation(
                settings=settings,
                title=title,
                parent_id=parent,
                branch_at=history[-1]["id"] if history else None,
            )
            s.add(c)
            s.flush()
            key = c.id
            for m in history:
                s.add(
                    Message(
                        conversation_id=key,
                        **{k: v for k, v in m.items() if k not in ("id", "conversation_id")},
                    )
                )
        return self.get(key)

    @staticmethod
    def _change(s, chat, **changes):
        guard = (
            update(Conversation)
            .where(Conversation.id == chat["id"], Conversation.version == chat["version"])
            .values(updated_at=now(), version=Conversation.version + 1, **changes)
        )
        if s.execute(guard).rowcount != 1:
            raise Conflict("Диалог изменился. Обновите страницу.")

    def patch(self, chat, **changes):
        with Session(self.engine) as s, s.begin():
            self._change(s, chat, **changes)
        return self.get(chat["id"])

    def delete(self, chat):
        with Session(self.engine) as s, s.begin():
            self._change(s, chat)
            s.delete(s.get(Conversation, chat["id"]))

    def save(self, chat, question, answer, stats, title=None, regenerate=False):
        key, model = chat["id"], chat["settings"]["model"]
        data = dict(content=answer, model=model, created_at=now(), **stats)
        changes = {"title": title} if title else {}
        if regenerate and chat["summary_count"] == len(chat["messages"]):
            changes.update(summary="", summary_count=0)
        with Session(self.engine) as s, s.begin():
            self._change(s, chat, **changes)
            if regenerate:
                m = s.get(Message, chat["messages"][-1]["id"])
                m.variants = [*m.variants, {k: getattr(m, k) for k in data}]
                for k, v in data.items():
                    setattr(m, k, v)
            else:
                s.add(
                    Message(
                        conversation_id=key,
                        role="user",
                        content=question,
                        tokens=count(model, question),
                        model=model,
                        created_at=data["created_at"],
                    )
                )
                s.add(Message(conversation_id=key, role="assistant", **data))

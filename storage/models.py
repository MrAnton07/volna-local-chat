from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now():
    return datetime.now(UTC).isoformat()


class Base(DeclarativeBase):
    pass


class Conversation(Base):
    __tablename__ = "conversation"
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: uuid4().hex)
    title: Mapped[str] = mapped_column(default="Новый диалог")
    settings: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now, index=True)
    version: Mapped[int] = mapped_column(default=1)
    summary: Mapped[str] = mapped_column(default="")
    summary_count: Mapped[int] = mapped_column(default=0)
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversation.id", ondelete="SET NULL")
    )
    branch_at: Mapped[int | None]


class Message(Base):
    __tablename__ = "message"
    __table_args__ = (CheckConstraint("role IN ('user','assistant')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversation.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[str]
    tokens: Mapped[int]
    created_at: Mapped[str] = mapped_column(default=now)
    model: Mapped[str]
    ttft_ms: Mapped[float | None]
    speed: Mapped[float | None]
    variants: Mapped[list] = mapped_column(JSON, default=list)

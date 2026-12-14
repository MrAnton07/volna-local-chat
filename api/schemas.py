from pydantic import BaseModel, ConfigDict, Field

from llm.client import DEFAULT_MODEL


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Settings(Input):
    model: str = Field(DEFAULT_MODEL, min_length=1, max_length=150)
    system: str = Field(
        "Ты полезный ассистент. Отвечай на языке пользователя. Пиши ясно и по существу.",
        max_length=4000,
    )
    temperature: float = Field(0.7, ge=0, le=2)
    top_p: float = Field(0.9, ge=0.01, le=1)
    max_tokens: int = Field(2048, ge=1, le=8192)


class Create(Settings):
    title: str = Field("Новый диалог", min_length=1, max_length=100)


class Patch(Input):
    title: str | None = Field(None, min_length=1, max_length=100)
    settings: Settings | None = None


class Question(Input):
    content: str = Field(min_length=1, max_length=12000)


class Branch(Input):
    message_id: int = Field(gt=0)

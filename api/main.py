import json
import logging
import os
from contextlib import aclosing, asynccontextmanager
from time import perf_counter

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from llm.client import DEFAULT_MODEL, ModelError, Provider, connection
from llm.context import WINDOW, ContextError, prepare
from storage import Conflict, Store

from .schemas import Branch, Create, Patch, Question, Settings
from .service import generate, summarize, title_for

log = logging.getLogger("uvicorn.error")
SSE = {200: {"content": {"text/event-stream": {}}}}


def event(name, data):
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def create_app(path=None, provider=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Store(path or os.getenv("DB_PATH", "data/chat.db"))
        try:
            async with connection() as http:
                app.state.provider = provider or Provider(http)
                yield
        finally:
            app.state.store.close()

    app = FastAPI(title="Волна · Локальный чат", version="2.0", lifespan=lifespan)
    active = set()

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ModelError)
    async def model_error(request, exc):
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    def read(key, writing=False):
        if writing and key in active:
            raise Conflict("Дождитесь завершения генерации.")
        chat = app.state.store.get(key)
        if chat is None:
            raise HTTPException(404, "Диалог не найден.")
        return chat

    async def require_model(chat):
        if chat["settings"]["model"] not in await app.state.provider.models():
            raise ModelError("Модель недоступна. Выберите другую модель.")

    @app.get("/health")
    async def health():
        return {"ok": True}

    @app.get("/config")
    async def config():
        try:
            models = await app.state.provider.models()
            online = True
        except ModelError:
            models, online = [], False
        default = DEFAULT_MODEL if not models or DEFAULT_MODEL in models else models[0]
        return {
            "online": online,
            "models": models,
            "context": WINDOW,
            "defaults": Settings(model=default).model_dump(),
        }

    @app.get("/conversations")
    async def conversations():
        return app.state.store.list()

    @app.post("/conversations", status_code=201)
    async def create(body: Create | None = None):
        body = body or Create(**(await config())["defaults"])
        return app.state.store.create(body.model_dump(exclude={"title"}), body.title)

    @app.get("/conversations/{id}")
    async def get(id: str):
        return read(id)

    @app.patch("/conversations/{id}")
    async def patch(id: str, body: Patch):
        chat = read(id, True)
        return app.state.store.patch(chat, **body.model_dump(exclude_none=True))

    @app.delete("/conversations/{id}", status_code=204)
    async def delete(id: str):
        app.state.store.delete(read(id, True))
        return Response(status_code=204)

    @app.post("/conversations/{id}/branch", status_code=201)
    async def branch(id: str, body: Branch):
        chat = read(id, True)
        for i, m in enumerate(chat["messages"]):
            if m["id"] == body.message_id and m["role"] == "assistant":
                return app.state.store.create(
                    chat["settings"],
                    ("Ветка · " + chat["title"])[:100],
                    id,
                    chat["messages"][: i + 1],
                )
        raise HTTPException(422, "Укажите ответ ассистента в этом диалоге.")

    async def transform(key, operation):
        chat = read(key, True)
        history = chat["messages"]
        if not history:
            raise HTTPException(422, "Сначала задайте вопрос.")
        active.add(key)
        try:
            await require_model(chat)
            if operation == "title":
                title = await title_for(
                    app.state.provider,
                    chat["settings"],
                    history[0]["content"],
                    history[1]["content"],
                )
                return app.state.store.patch(chat, title=title)
            summary = await summarize(app.state.provider, chat)
            return app.state.store.patch(chat, summary=summary, summary_count=len(history))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        finally:
            active.discard(key)

    @app.post("/conversations/{id}/summarize")
    async def summary(id: str):
        return await transform(id, "summary")

    @app.post("/conversations/{id}/title")
    async def title(id: str):
        return await transform(id, "title")

    async def stream(key, question=None):
        started = perf_counter()
        chat = read(key, True)
        regenerate = question is None
        context = chat
        if regenerate:
            if not chat["messages"]:
                raise HTTPException(422, "Нет ответа для регенерации.")
            question = chat["messages"][-2]["content"]
            context = dict(chat, messages=chat["messages"][:-2])
            if chat["summary_count"] > len(context["messages"]):
                context.update(summary="", summary_count=0)
        try:
            messages = prepare(context, question)
        except ContextError as exc:
            raise HTTPException(422, str(exc)) from exc
        await require_model(chat)
        if read(key, True)["version"] != chat["version"]:
            raise Conflict("Диалог изменился. Обновите страницу.")

        async def frames():
            try:
                yield event(
                    "start",
                    {
                        "conversation_id": key,
                        "model": chat["settings"]["model"],
                        "context_messages": len(messages),
                    },
                )
                async with aclosing(
                    generate(
                        app.state.store,
                        app.state.provider,
                        chat,
                        question,
                        messages,
                        regenerate,
                        started,
                    )
                ) as results:
                    async for name, data in results:
                        yield event(name, data)
            except (ModelError, Conflict) as exc:
                yield event("error", {"message": str(exc)})
            except SQLAlchemyError:
                yield event("error", {"message": "Не удалось записать ответ в базу."})
            finally:
                active.discard(key)

        active.add(key)
        return StreamingResponse(
            frames(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/conversations/{id}/messages", response_class=StreamingResponse, responses=SSE)
    async def send(id: str, body: Question):
        return await stream(id, body.content)

    @app.post("/conversations/{id}/regenerate", response_class=StreamingResponse, responses=SSE)
    async def regenerate(id: str):
        return await stream(id)

    return app


app = create_app()

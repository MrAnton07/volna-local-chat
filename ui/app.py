"""Streamlit client for the local SSE API."""

import base64
import html
import json
import os
import time
from pathlib import Path

import httpx
import streamlit as st

API = os.getenv("API_URL", "http://127.0.0.1:8000")
st.set_page_config(
    page_title="Волна · Локальный чат",
    page_icon=":material/graphic_eq:",
    layout="wide",
    initial_sidebar_state="auto",
)
st.html(Path(__file__).with_name("style.css"))
state = st.session_state
state.setdefault("current", None)
state.setdefault("draft", {})
state.setdefault("pending", None)
state.setdefault("regenerate", False)


def call(method, route, **kwargs):
    try:
        r = httpx.request(method, API + route, timeout=320, trust_env=False, **kwargs)
        r.raise_for_status()
        return r.json() if r.content else None
    except httpx.HTTPError as error:
        if isinstance(error, httpx.HTTPStatusError):
            detail = (
                error.response.json().get("detail")
                if "json" in error.response.headers.get("content-type", "")
                else None
            )
            st.error(
                detail
                if isinstance(detail, str)
                else f"Ошибка API ({error.response.status_code}). Проверьте параметры."
            )
        else:
            st.error("Нет связи с FastAPI. Проверьте запуск сервера.")
        if st.button("Подключиться снова"):
            st.rerun()
        st.stop()


def events(key, question, retry):
    action = "regenerate" if retry else "messages"
    with httpx.stream(
        "POST",
        f"{API}/conversations/{key}/{action}",
        json=None if retry else {"content": question},
        timeout=320,
        trust_env=False,
    ) as response:
        if response.is_error:
            response.read()
            raise ValueError(response.json().get("detail", "Ошибка запроса."))
        name = ""
        for line in response.iter_lines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:])
                if name == "token":
                    yield data["text"]
                elif name == "error":
                    raise ValueError(data["message"])
                elif name == "done":
                    return
        raise ValueError("Соединение прервано. Повторите запрос.")


def switch(key=None):
    state.current = key
    state.pending = None
    state.draft = {}
    state.regenerate = False
    state.pop("entry", None)
    state.pop("search", None)


def fill(text):
    state.entry = text


def model_name(tag):
    return {"qwen3:30b-instruct": "Qwen3 30B Instruct", "qwen2.5:1.5b": "Qwen2.5 1.5B"}.get(
        tag, tag
    )


def save_config(value):
    if state.current:
        call("PATCH", route, json={"settings": value})
    else:
        state.draft = value
    st.rerun()


@st.dialog("Параметры диалога", icon=":material/tune:")
def preferences():
    with st.form("preferences", border=False):
        system = st.text_area("Системный промпт", cfg["system"], height=132, max_chars=4000)
        temp = st.slider(
            "Температура",
            0.0,
            2.0,
            float(cfg["temperature"]),
            0.05,
            help="Чем выше значение, тем разнообразнее ответы.",
        )
        top = st.slider(
            "Top P",
            0.01,
            1.0,
            float(cfg["top_p"]),
            0.01,
            help="Доля вероятности, которую охватывает выбор следующего токена.",
        )
        length = st.number_input("Максимум токенов в ответе", 1, 8192, cfg["max_tokens"])
        st.caption(f"Контекст модели · {info['context']} токенов, включая ответ")
        if st.form_submit_button("Сохранить", type="primary", width="stretch"):
            save_config(dict(cfg, system=system, temperature=temp, top_p=top, max_tokens=length))
    if st.button("Вернуть начальные настройки", width="stretch", type="tertiary"):
        save_config(dict(info["defaults"], model=cfg["model"]))


@st.dialog("Управление диалогом")
def manage():
    title = st.text_input("Название", chat["title"], max_chars=100)
    if st.button("Сохранить название", type="primary", width="stretch", disabled=not title.strip()):
        call("PATCH", route, json={"title": title})
        st.rerun()
    if chat["messages"] and st.button(
        "Подобрать заголовок с помощью модели",
        icon=":material/auto_awesome:",
        width="stretch",
        disabled=not ready,
    ):
        with st.spinner("Подбираю заголовок…"):
            call("POST", route + "/title")
        st.rerun()
    export = "\n\n".join(
        f"**{m['model'] if m['role'] == 'assistant' else 'Вы'}**\n\n{m['content']}"
        for m in chat["messages"]
    )
    st.download_button(
        "Скачать в Markdown",
        f"# {chat['title']}\n\n{export}",
        file_name="chat.md",
        mime="text/markdown",
        icon=":material/download:",
        width="stretch",
    )
    st.download_button(
        "Скачать в JSONL",
        json.dumps(chat, ensure_ascii=False) + "\n",
        file_name="chat.jsonl",
        mime="application/x-ndjson",
        icon=":material/download:",
        width="stretch",
    )
    st.divider()
    confirm = st.checkbox("Удалить диалог вместе со всей историей")
    if st.button("Удалить", disabled=not confirm, width="stretch", icon=":material/delete:"):
        call("DELETE", route)
        switch()
        st.rerun()


info = call("GET", "/config")
history = call("GET", "/conversations")
if state.current and not any(c["id"] == state.current for c in history):
    switch()
route = f"/conversations/{state.current}"
chat = call("GET", route) if state.current else None
cfg = chat["settings"] if chat else state.draft or info["defaults"]
models = info["models"]
if not chat and not state.draft and models and cfg["model"] not in models:
    cfg = dict(cfg, model=models[0])
ready = cfg["model"] in models

with st.sidebar:
    bars = "".join(f'<i style="height:{v}px"></i>' for v in [10, 21, 30, 17, 24, 12])
    st.html(f'<div class="brand"><div class="mark">{bars}</div>Волна</div>')
    st.button(
        "Новый диалог",
        icon=":material/add:",
        key="new",
        type="primary",
        width="stretch",
        on_click=switch,
    )
    query = st.text_input(
        "Поиск",
        placeholder="Поиск диалогов",
        icon=":material/search:",
        key="search",
        label_visibility="collapsed",
    )
    st.html('<div class="history">История</div>')
    matches = [c for c in history if query.casefold() in c["title"].casefold()]
    if not matches:
        st.html(
            '<div class="empty">'
            + ("Ничего не найдено" if query else "Здесь появятся ваши диалоги")
            + "</div>"
        )
    for item in matches:
        is_active = item["id"] == state.current
        label = html.escape(item["title"][:34]) + ("…" if len(item["title"]) > 34 else "")
        st.button(
            label.replace("!", r"\!"),
            key=("active" if is_active else "row") + item["id"],
            icon=":material/chat_bubble_outline:",
            on_click=switch,
            args=(item["id"],),
            width="stretch",
            type="tertiary",
            wrap=False,
        )
    status = "Модель доступна" if ready else "Нет подключения к модели"
    st.html(f'<div class="connection"><i class="{"up" if ready else "down"}"></i>{status}</div>')

with st.container(horizontal=True, vertical_alignment="center", key="top"):
    choices = list(dict.fromkeys([cfg["model"], *models]))
    selected = st.selectbox(
        "Модель",
        choices,
        format_func=model_name,
        icon=":material/memory:",
        label_visibility="collapsed",
        width=265,
        key=f"picker_{state.current}_{cfg['model']}",
    )
    if selected != cfg["model"]:
        save_config(dict(cfg, model=selected))
    st.space("stretch")
    if st.button("Параметры", icon=":material/tune:", key="prefs"):
        preferences()
    if (
        chat
        and chat["messages"]
        and st.button("Резюме", icon=":material/summarize:", disabled=not ready)
    ):
        with st.spinner("Составляю резюме диалога…"):
            call("POST", route + "/summarize")
        st.rerun()
    if chat and st.button("", icon=":material/more_horiz:", help="Управление диалогом"):
        manage()

if not ready:
    if info["online"]:
        st.info(
            f"Модель {cfg['model']} ещё не загружена. Дождитесь загрузки или выберите другую модель."
        )
        st.code("ollama pull " + cfg["model"], language="bash")
    else:
        st.warning("Сервер модели недоступен. Запустите Ollama и проверьте подключение.")
    if st.button("Проверить подключение", icon=":material/refresh:"):
        st.rerun()


def user_message(question):
    with st.chat_message("user", avatar=":material/person:"):
        st.html(f'<div class="question">{html.escape(question)}</div>')


def assistant_label(model):
    st.html(f'<div class="assistant">{html.escape(model_name(model))}</div>')


def submit():
    if state.entry and state.entry.strip():
        state.pending = state.entry.strip()


placeholder = "Напишите сообщение…"
empty = not (chat and chat["messages"]) and not state.pending
if empty:
    with st.container(key="welcome"):
        svg = Path(__file__).with_name("wave.svg").read_bytes()
        encoded = base64.b64encode(svg).decode()
        st.html(
            f'<div class="hero"><img alt="" src="data:image/svg+xml;base64,{encoded}">'
            '<div class="headline">С чего начнём?</div></div>'
        )
        st.chat_input(
            placeholder,
            key="entry",
            on_submit=submit,
            max_chars=12000,
            disabled=not ready,
            submit_mode="stop",
            height=78,
        )
        with st.container(horizontal=True, horizontal_alignment="center", key="ideas"):
            ideas = [
                ("Код", "code", "Напиши на Python функцию, которая "),
                ("Объяснение", "lightbulb", "Объясни простыми словами и приведи пример: "),
                ("План", "checklist", "Составь пошаговый план для задачи: "),
                ("Идеи", "auto_awesome", "Предложи пять разных идей для "),
            ]
            for name, icon, prompt in ideas:
                st.button(
                    name,
                    icon=f":material/{icon}:",
                    key="idea_" + icon,
                    on_click=fill,
                    args=(prompt,),
                )
else:
    with st.container(key="transcript"):
        if chat and chat["summary"]:
            with st.expander(f"Резюме · {chat['summary_count'] // 2} пар сообщений", expanded=True):
                st.markdown(chat["summary"])
                st.caption("Используется в новых запросах. Исходная переписка сохранена.")
        history_items = chat["messages"] if chat else []
        if state.regenerate:
            history_items = history_items[:-2]
        for message in history_items:
            if message["role"] == "user":
                user_message(message["content"])
                continue
            with st.chat_message("assistant", avatar=":material/graphic_eq:"):
                assistant_label(message["model"])
                st.markdown(message["content"])
                details = [f"{message['tokens']} ток."]
                if message["ttft_ms"] is not None:
                    details.append(f"первый токен за {message['ttft_ms'] / 1000:.2f} с")
                if message["speed"]:
                    details.append(f"{message['speed']} ток/с")
                st.caption(" · ".join(details))
                if message["variants"]:
                    with st.expander("Предыдущие версии ответа"):
                        for i, version in enumerate(message["variants"], 1):
                            st.caption(f"Версия {i} · {version['model']}")
                            st.markdown(version["content"])
                with st.container(horizontal=True, gap="small"):
                    if (
                        message == history_items[-1]
                        and not state.pending
                        and st.button(
                            "Повторить",
                            icon=":material/refresh:",
                            type="tertiary",
                            disabled=not ready,
                        )
                    ):
                        state.pending = history_items[-2]["content"]
                        state.regenerate = True
                        st.rerun()
                    if st.button(
                        "Создать ветку",
                        key="branch_" + str(message["id"]),
                        icon=":material/account_tree:",
                        type="tertiary",
                        disabled=bool(state.pending),
                    ):
                        child = call("POST", route + "/branch", json={"message_id": message["id"]})
                        switch(child["id"])
                        st.rerun()
        reply = st.container()
    st.chat_input(
        placeholder,
        key="entry",
        max_chars=12000,
        on_submit=submit,
        disabled=not ready,
        submit_mode="stop",
    )
    if state.pending:
        question, retry = state.pending, state.regenerate
        state.pending, state.regenerate = None, False
        if not chat:
            chat = call("POST", "/conversations", json=cfg)
            state.current = chat["id"]
        with reply:
            user_message(question)
            with st.chat_message("assistant", avatar=":material/graphic_eq:"):
                assistant_label(cfg["model"])
                box = st.empty()
                box.caption("Готовлю ответ…")
                answer = ""
                last = 0
                try:
                    for piece in events(state.current, question, retry):
                        answer += piece
                        if time.monotonic() - last > 0.04:
                            box.markdown(answer + " ▍")
                            last = time.monotonic()
                    box.markdown(answer)
                    st.rerun()
                except (ValueError, httpx.HTTPError) as exc:
                    box.error(
                        str(exc) if isinstance(exc, ValueError) else "Потеряно соединение с API."
                    )
                    st.button("Вернуть вопрос в поле ввода", on_click=fill, args=(question,))

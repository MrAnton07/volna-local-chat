"""Terminal chat and local database commands."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from time import perf_counter

from api.schemas import Settings
from api.service import generate
from llm.client import DEFAULT_MODEL, ModelError, Provider, connection
from llm.context import prepare
from storage import Conflict, Store


def render(rows, fmt):
    if fmt == "jsonl":
        return "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    lines = []
    for row in rows:
        lines.append(f"# {row['title']}\n\n`{row['id']}` · {row['updated_at']}")
        if "settings" in row:
            lines.append("**Системный промпт**\n\n" + row["settings"]["system"])
        if row.get("summary"):
            lines.append("**Резюме**\n\n" + row["summary"])
        for m in row.get("messages", []):
            who = "Вы" if m["role"] == "user" else m["model"]
            lines.append(f"**{who}**\n\n{m['content']}")
    return "\n\n".join(lines)


def require(store, key):
    chat = store.get(key)
    if not chat:
        raise ValueError(f"Нет диалога {key}")
    return chat


async def interactive(store, args):
    chat = require(store, args.id) if args.id else None
    async with connection() as http:
        provider = Provider(http)
        settings = (
            chat["settings"]
            if chat
            else Settings(
                model=args.model,
                system=args.system,
                max_tokens=args.max_tokens,
                temperature=args.temperature,
            ).model_dump()
        )
        if settings["model"] not in await provider.models():
            raise ModelError("Модель недоступна. Проверьте LLM_BASE_URL и --model.")
        while True:
            try:
                question = input("Вы > " if sys.stdin.isatty() else "").strip()
            except EOFError:
                return
            if question in ("/exit", "/quit"):
                return
            if not question:
                continue
            if chat is None:
                chat = store.create(settings)
                print("Диалог", chat["id"], file=sys.stderr)
            messages = prepare(chat, question)
            async for event, data in generate(
                store, provider, chat, question, messages, False, perf_counter()
            ):
                if event == "token":
                    print(data["text"], end="", flush=True)
            print()
            chat = require(store, chat["id"])


def main(argv=None):
    p = argparse.ArgumentParser(prog="chat")
    p.add_argument("--db", default=os.getenv("DB_PATH", "data/chat.db"))
    commands = p.add_subparsers(dest="command")
    cli = commands.add_parser("interactive", aliases=["run"])
    cli.add_argument("--id")
    cli.add_argument("--model", default=DEFAULT_MODEL)
    cli.add_argument("--system", default=Settings().system)
    cli.add_argument("--temperature", type=float, default=0.7)
    cli.add_argument("--max-tokens", type=int, default=2048)
    for name in ("list", "show", "export"):
        sub = commands.add_parser(name)
        if name == "show":
            sub.add_argument("id")
        if name == "export":
            sub.add_argument("id", nargs="?")
        sub.add_argument(
            "--format", choices=("jsonl", "md"), default="jsonl" if name == "export" else "md"
        )
        sub.add_argument("--output", "-o", type=Path)
    args = p.parse_args(argv)
    if not args.command:
        args = p.parse_args(["--db", args.db, "interactive"])
    store = Store(args.db)
    try:
        if args.command in ("interactive", "run"):
            asyncio.run(interactive(store, args))
            return
        if args.command == "list":
            rows = store.list()
        elif args.id:
            rows = [require(store, args.id)]
        else:
            rows = [require(store, row["id"]) for row in store.list()]
        text = render(rows, args.format)
        if args.output:
            args.output.write_text(text + "\n" if text else "", encoding="utf-8")
        elif text:
            print(text)
    except (ValueError, Conflict, ModelError) as exc:
        p.exit(1, f"{exc}\n")
    finally:
        store.close()


if __name__ == "__main__":
    main()

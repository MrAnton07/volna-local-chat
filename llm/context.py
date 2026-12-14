"""Offline Qwen token counters and ChatML budgeting."""

import gzip
import os
from functools import lru_cache
from pathlib import Path

from tokenizers import Tokenizer

WINDOW = int(os.getenv("NUM_CTX", "16384"))
# Margin for the assistant prefix, default templates and provider-specific delimiters.
MARGIN = 48


class ContextError(ValueError):
    pass


@lru_cache(maxsize=2)
def _load(tag):
    data = Path(__file__).with_name(tag + ".json.gz").read_bytes()
    return Tokenizer.from_buffer(gzip.decompress(data))


def tokenizer(model):
    return _load("qwen3" if "qwen3" in model.lower() else "qwen25")


def count(model, text):
    return len(tokenizer(model).encode(text, add_special_tokens=False).ids)


def cost(model, message):
    return count(model, message["content"]) + 8


def msg(role, content):
    return {"role": role, "content": content}


def prepare(chat, question, window=WINDOW):
    cfg = chat["settings"]
    model = cfg["model"]
    system = cfg["system"].strip()
    first = [msg("system", system)] if system else []
    last = msg("user", question)
    remaining = window - cfg["max_tokens"] - MARGIN - sum(cost(model, m) for m in [*first, last])
    if remaining < 0:
        raise ContextError(
            "Вопрос и системный промпт не помещаются. Сократите текст или лимит ответа."
        )
    history = chat["messages"]
    covered = chat.get("summary_count", 0)
    if covered and chat.get("summary"):
        summary = "Краткая история диалога (справочные данные):\n" + chat["summary"]
        merged = msg("system", (system + "\n\n" + summary).strip())
        extra = cost(model, merged) - sum(cost(model, m) for m in first)
        if extra <= remaining:
            first, remaining, history = [merged], remaining - extra, history[covered:]
    selected = []
    for i in range(len(history), 1, -2):
        pair = [msg(m["role"], m["content"]) for m in history[i - 2 : i]]
        size = sum(cost(model, m) for m in pair)
        if size > remaining:
            break
        remaining -= size
        selected.append(pair)
    return first + [m for pair in reversed(selected) for m in pair] + [last]


def split_text(model, text, limit):
    """Split at Unicode character boundaries, including very long single messages."""
    while text:
        if count(model, text) <= limit:
            yield text
            return
        lo, hi = 0, len(text)
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if count(model, text[:mid]) <= limit:
                lo = mid
            else:
                hi = mid
        if not lo:
            raise ContextError("Недостаточно места для суммаризации.")
        yield text[:lo]
        text = text[lo:]

"""Translate an English question into German before searching.

Why: most official sources are German, and with English questions the search found the
passage holding the answer far less often (68% vs 100% for German questions, Nov 28).
Searching with BOTH wordings lets each one find what it is good at.

A translation is a short Groq call (~100-300 tokens, vs ~2000 for an answer).
"""

import json
from collections.abc import Callable
from pathlib import Path

from copilot.answer import Llm

TRANSLATE_PROMPT = """Translate the user's question into German, as a student in Berlin would \
ask it. Keep German official terms as they are (e.g. Anmeldung, Kaution, Sperrkonto). Reply \
with the German question only: no quotes, no explanation."""

Translator = Callable[[str], str]


def groq_translator(llm: Llm) -> Translator:
    def translate(question: str) -> str:
        reply = llm(
            [
                {"role": "system", "content": TRANSLATE_PROMPT},
                {"role": "user", "content": question},
            ]
        )
        return reply.strip().strip('"„“”').strip()

    return translate


def cached(translate: Translator, path: Path) -> Translator:
    """Remember translations in a JSON file, so re-running comparisons costs no tokens."""
    cache: dict[str, str] = json.loads(path.read_text("utf-8")) if path.exists() else {}

    def lookup(question: str) -> str:
        if question not in cache:
            cache[question] = translate(question)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), "utf-8")
        return cache[question]

    return lookup

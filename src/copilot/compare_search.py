"""Compare search strategies on the eval questions.

    uv run python -m copilot.compare_search

For each strategy, runs the search for every answerable question that has `evidence` and
reports how often the passage holding the answer is among the first 5 (what the model gets
today) and the first 8 results. Needs the database (docker compose up -d db) and the
embedding model.

The "+ German translation" strategies translate each English question once with Groq
(~40 short calls the first time). Translations are saved in data/processed/translations.json,
so running the comparison again costs no tokens.

Change STRATEGIES below to try other settings. The winner goes into the search defaults.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from copilot.evaluate import (
    QUESTIONS_FILE,
    Question,
    call_with_patience,
    evidence_rank,
    load_questions,
    retrieval_rank,
)
from copilot.language import detect_language
from copilot.search import SearchResult, hybrid_search_multi, search

TRANSLATIONS_FILE = Path("data/processed/translations.json")

# A strategy gets the question's wordings (original, plus German translation if it was
# English) with their embeddings, and returns the results.
Strategy = Callable[[object, list[str], list, int], list[SearchResult]]


def hybrid(
    common_share: float | None = None, semantic_weight: float = 2.0, translated: bool = False
) -> Strategy:
    def run(conn, wordings, embeddings, limit):
        n = len(wordings) if translated else 1
        return hybrid_search_multi(
            conn,
            wordings[:n],
            embeddings[:n],
            limit,
            common_share=common_share,
            semantic_weight=semantic_weight,
        )

    return run


def meaning_only(conn, wordings, embeddings, limit):
    return search(conn, embeddings[0], limit=limit)


STRATEGIES: dict[str, Strategy] = {
    "hybrid (current: equal weights)": hybrid(semantic_weight=1.0),
    "hybrid, meaning x2": hybrid(semantic_weight=2.0),
    "meaning only": meaning_only,
    "hybrid, skip words in >10% of passages": hybrid(common_share=0.10, semantic_weight=1.0),
    "hybrid + German translation": hybrid(translated=True),
    "hybrid + German translation, equal weights": hybrid(semantic_weight=1.0, translated=True),
}


@dataclass
class Score:
    page_hits: int = 0
    passage_at_5: int = 0
    passage_at_8: int = 0
    passage_at_5_en: int = 0
    passage_at_5_de: int = 0
    missed: list[str] = field(default_factory=list)


def evaluate(strategy: Strategy, conn, questions: list[Question], wordings, embeddings) -> Score:
    score = Score()
    for q, words, embs in zip(questions, wordings, embeddings, strict=True):
        results = strategy(conn, words, embs, 8)
        if retrieval_rank(q.expected_urls, [r.url for r in results[:5]]):
            score.page_hits += 1
        rank = evidence_rank(q.evidence, [r.text for r in results])
        if rank and rank <= 5:
            score.passage_at_5 += 1
            if q.language == "en":
                score.passage_at_5_en += 1
            else:
                score.passage_at_5_de += 1
        else:
            score.missed.append(q.id)
        if rank:
            score.passage_at_8 += 1
    return score


def load_translator():
    """A Groq translator that waits out per-minute limits and caches its answers."""
    from copilot.answer import groq_llm
    from copilot.config import get_settings
    from copilot.translate import cached, groq_translator

    settings = get_settings()
    if not settings.groq_api_key:
        raise SystemExit("GROQ_API_KEY is not set: needed once to translate the questions")
    translate = groq_translator(groq_llm(settings.groq_api_key, settings.translate_model))
    return cached(lambda q: call_with_patience(lambda: translate(q)), TRANSLATIONS_FILE)


def main() -> None:
    from copilot.config import get_settings
    from copilot.db import connect
    from copilot.embed import embed_texts

    questions = [q for q in load_questions(QUESTIONS_FILE) if q.evidence and not q.should_refuse]
    n_en = sum(q.language == "en" for q in questions)
    n_de = len(questions) - n_en
    print(f"{len(questions)} questions with evidence ({n_en} English, {n_de} German)")

    translate = load_translator()
    wordings = []
    for q in questions:
        words = [q.question]
        if detect_language(q.question) == "en":
            words.append(translate(q.question))
        wordings.append(words)
    print(f"Translations: {TRANSLATIONS_FILE} (e.g. {wordings[0][-1]!r})\n")
    flat = embed_texts([w for words in wordings for w in words])
    embeddings, i = [], 0
    for words in wordings:
        embeddings.append(flat[i : i + len(words)])
        i += len(words)

    def pct(part: int, whole: int) -> str:
        return f"{100 * part / whole:3.0f}%" if whole else " n/a"

    header = f"{'strategy':<44} {'page@5':>7} {'passage@5':>10} {'@8':>5} {'EN@5':>6} {'DE@5':>6}"
    print(header)
    print("-" * len(header))
    results = {}
    with connect(get_settings().database_url) as conn:
        for name, strategy in STRATEGIES.items():
            s = evaluate(strategy, conn, questions, wordings, embeddings)
            results[name] = s
            n = len(questions)
            print(
                f"{name:<44} {pct(s.page_hits, n):>7} {pct(s.passage_at_5, n):>10}"
                f" {pct(s.passage_at_8, n):>5} {pct(s.passage_at_5_en, n_en):>6}"
                f" {pct(s.passage_at_5_de, n_de):>6}"
            )
    print("\nAnswer passage missed in the top 5:")
    for name, s in results.items():
        print(f"  {name}: {', '.join(s.missed) or 'none'}")


if __name__ == "__main__":
    main()

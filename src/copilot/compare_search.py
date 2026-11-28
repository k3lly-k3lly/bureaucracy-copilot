"""Compare search strategies on the eval questions, without calling Groq.

    uv run python -m copilot.compare_search

For each strategy, runs the search for every answerable question that has `evidence` and
reports how often the passage holding the answer is among the first 5 (what the model gets
today) and the first 8 results. Needs the database (docker compose up -d db) and the
embedding model, but no Groq tokens.

Change STRATEGIES below to try other settings. The winner goes into answer/search defaults.
"""

from collections.abc import Callable
from dataclasses import dataclass

from copilot.evaluate import QUESTIONS_FILE, Question, evidence_rank, load_questions, retrieval_rank
from copilot.search import SearchResult, hybrid_search, search

Strategy = Callable[[object, str, list[float], int], list[SearchResult]]


def hybrid(common_share: float | None = None, semantic_weight: float = 1.0) -> Strategy:
    def run(conn, question, embedding, limit):
        return hybrid_search(
            conn,
            question,
            embedding,
            limit=limit,
            common_share=common_share,
            semantic_weight=semantic_weight,
        )

    return run


def meaning_only(conn, question, embedding, limit):
    return search(conn, embedding, limit=limit)


STRATEGIES: dict[str, Strategy] = {
    "hybrid (current: meaning x2)": hybrid(),
    "hybrid, equal weights (before Nov 28)": hybrid(semantic_weight=1.0),
    "meaning only": meaning_only,
    "hybrid, skip words in >10% of passages": hybrid(common_share=0.10, semantic_weight=1.0),
    "hybrid, skip words in >5% of passages": hybrid(common_share=0.05, semantic_weight=1.0),
    "hybrid, skip >10%, meaning x2": hybrid(common_share=0.10, semantic_weight=2.0),
}


@dataclass
class Score:
    page_hits: int = 0
    passage_at_5: int = 0
    passage_at_8: int = 0
    passage_at_5_en: int = 0
    passage_at_5_de: int = 0
    missed: list[str] | None = None


def evaluate(
    strategy: Strategy, conn, questions: list[Question], embeddings: list[list[float]]
) -> Score:
    score = Score(missed=[])
    for q, embedding in zip(questions, embeddings, strict=True):
        results = strategy(conn, q.question, embedding, 8)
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


def main() -> None:
    from copilot.config import get_settings
    from copilot.db import connect
    from copilot.embed import embed_texts

    questions = [q for q in load_questions(QUESTIONS_FILE) if q.evidence and not q.should_refuse]
    n_en = sum(q.language == "en" for q in questions)
    n_de = len(questions) - n_en
    print(f"{len(questions)} questions with evidence ({n_en} English, {n_de} German)\n")
    embeddings = embed_texts([q.question for q in questions])

    def pct(part: int, whole: int) -> str:
        return f"{100 * part / whole:3.0f}%" if whole else " n/a"

    header = f"{'strategy':<42} {'page@5':>7} {'passage@5':>10} {'@8':>5} {'EN@5':>6} {'DE@5':>6}"
    print(header)
    print("-" * len(header))
    results = {}
    with connect(get_settings().database_url) as conn:
        for name, strategy in STRATEGIES.items():
            s = evaluate(strategy, conn, questions, embeddings)
            results[name] = s
            n = len(questions)
            print(
                f"{name:<42} {pct(s.page_hits, n):>7} {pct(s.passage_at_5, n):>10}"
                f" {pct(s.passage_at_8, n):>5} {pct(s.passage_at_5_en, n_en):>6}"
                f" {pct(s.passage_at_5_de, n_de):>6}"
            )
    print("\nAnswer passage missed in the top 5:")
    for name, s in results.items():
        print(f"  {name}: {', '.join(s.missed) or 'none'}")


if __name__ == "__main__":
    main()

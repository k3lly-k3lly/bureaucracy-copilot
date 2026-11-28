"""Finding the chunks that answer a question.

Two ways of searching, each good at something different:

* Semantic (vector) search finds passages with the same MEANING, even across languages:
  "register my address" finds "Wohnsitz anmelden".
* Keyword (full-text) search finds passages containing the exact WORDS, which matters for
  specific terms like "Kaution", "Sperrkonto" or "§ 551" that meaning-search can blur.

hybrid_search() runs both and merges the two rankings with Reciprocal Rank Fusion (RRF).
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

from copilot.language import detect_language

log = logging.getLogger(__name__)

RRF_K = 60  # standard constant: dampens the influence of exact rank positions
CANDIDATES = 20  # how many results each method contributes before merging
# How much meaning-search counts in the merge, relative to keyword search. Measured with
# `python -m copilot.compare_search` (Nov 28, 49 questions with evidence): equal weights and
# meaning x2 both found the answer passage for 76%, so we keep the simpler equal weights.
# Skipping common keywords and adding a German translation each moved it by at most 1-2
# questions, so neither is switched on.
SEMANTIC_WEIGHT = 1.0


@dataclass
class SearchResult:
    id: str
    url: str
    topic: str
    section: str
    text: str
    similarity: float  # cosine similarity to the question: 1.0 = same meaning, ~0 = unrelated
    score: float = 0.0  # hybrid ranking score (higher = better); 0 for plain vector search


def search(conn, query_embedding, limit: int = 5, topic: str | None = None) -> list[SearchResult]:
    """Semantic search only: the `limit` chunks closest in meaning, best first.

    - `<=>` is pgvector's cosine distance: 0 = same direction (same meaning).
      Ordering by it, smallest first, gives the most similar chunks first.
    - similarity = 1 - distance, so 1.0 means identical meaning.
    - `WHERE %s IS NULL OR topic = %s` makes the topic filter optional.
    - Values are passed as %s parameters, never pasted into the SQL string,
      which protects against SQL injection.
    """
    sql = """
        SELECT id, url, topic, section, text, 1 - (embedding <=> %s::vector) AS similarity
        FROM chunks
        WHERE %s::text IS NULL OR topic = %s
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    """
    rows = conn.execute(sql, (query_embedding, topic, topic, query_embedding, limit)).fetchall()
    return [SearchResult(*row) for row in rows]


def query_words(conn, question: str) -> list[str]:
    """The question's words, normalised the way the index stores them ("Anmeldungen" ->
    "anmeld"). The question could be English or German, so both normalisations are kept."""
    english, german = conn.execute(
        "SELECT plainto_tsquery('english', %(q)s)::text, plainto_tsquery('german', %(q)s)::text",
        {"q": question},
    ).fetchone()
    words = re.findall(r"'((?:[^']|'')+)'", f"{english} {german}")
    return list(dict.fromkeys(words))  # remove duplicates, keep order


_doc_counts: dict[tuple[str, int], dict[str, int]] = {}


def document_counts(conn) -> tuple[int, dict[str, int]]:
    """How many passages there are, and in how many of them each word appears.

    Cached per schema and number of passages, so it is recomputed after `ingest load`
    changes the table (and tests, which use their own schema, get their own counts).
    """
    schema, total = conn.execute("SELECT current_schema(), count(*) FROM chunks").fetchone()
    key = (schema, total)
    if key not in _doc_counts:
        rows = conn.execute("SELECT word, ndoc FROM ts_stat('SELECT search_tsv FROM chunks')")
        _doc_counts[key] = dict(rows.fetchall())
    return total, _doc_counts[key]


def keyword_query(conn, question: str, common_share: float | None = None) -> str:
    """A full-text query matching ANY of the question's words (OR, not AND: a natural
    question rarely has all its words in one passage).

    common_share: leave out words that appear in more than this share of all passages,
    e.g. 0.1 = 10%. Words like "Germany" or "student" are everywhere and tell the search
    nothing, but they outnumber the rare words that matter ("Schufa", "Vollmacht").
    """
    words = query_words(conn, question)
    if common_share is not None and words:
        total, counts = document_counts(conn)
        rare = [w for w in words if counts.get(w, 0) <= common_share * total]
        words = rare or words  # if every word is common, keep them all rather than none
    return " | ".join(f"'{w}'" for w in words)


SEMANTIC_SQL = """
SELECT id FROM chunks
WHERE %(topic)s::text IS NULL OR topic = %(topic)s
ORDER BY embedding <=> %(emb)s::vector
LIMIT %(candidates)s
"""

KEYWORD_SQL = """
SELECT id FROM chunks
WHERE search_tsv @@ %(tsq)s::tsquery
  AND (%(topic)s::text IS NULL OR topic = %(topic)s)
ORDER BY ts_rank_cd(search_tsv, %(tsq)s::tsquery) DESC
LIMIT %(candidates)s
"""

FETCH_SQL = """
SELECT id, url, topic, section, text FROM chunks WHERE id = ANY(%(ids)s)
"""

SIMILARITY_SQL = """
SELECT 1 - (embedding <=> %(emb)s::vector) FROM chunks WHERE id = %(id)s
"""


def reciprocal_rank_fusion(rankings: list[tuple[list[str], float]], k: int = RRF_K) -> dict:
    """Merge ranked lists of ids: each list adds weight / (k + rank) to every id in it.

    An id ranked well by SEVERAL lists collects several contributions and rises to the top.
    """
    scores: dict[str, float] = {}
    for ids, weight in rankings:
        for rank, id_ in enumerate(ids, start=1):
            scores[id_] = scores.get(id_, 0.0) + weight / (k + rank)
    return scores


def hybrid_search_multi(
    conn,
    questions: list[str],
    query_embeddings: list,
    limit: int = 5,
    topic: str | None = None,
    *,
    common_share: float | None = None,
    semantic_weight: float = SEMANTIC_WEIGHT,
) -> list[SearchResult]:
    """Hybrid search for one question asked in several wordings (e.g. English + German).

    Every wording gets its own meaning-search list; the keyword search uses the words of all
    of them. All lists are merged with Reciprocal Rank Fusion.
    """
    params = {"topic": topic, "candidates": CANDIDATES}
    rankings = []
    for embedding in query_embeddings:
        rows = conn.execute(SEMANTIC_SQL, {**params, "emb": embedding}).fetchall()
        rankings.append(([r[0] for r in rows], semantic_weight))
    words = " | ".join(q for q in (keyword_query(conn, x, common_share) for x in questions) if q)
    if words:
        rows = conn.execute(KEYWORD_SQL, {**params, "tsq": words}).fetchall()
        rankings.append(([r[0] for r in rows], 1.0))

    scores = reciprocal_rank_fusion(rankings)
    best = sorted(scores, key=lambda id_: scores[id_], reverse=True)[:limit]
    rows = {r[0]: r for r in conn.execute(FETCH_SQL, {"ids": best}).fetchall()}
    results = []
    for id_ in best:
        # Similarity to the closest wording: the answer guardrail (MIN_SIMILARITY) uses it.
        similarity = max(
            conn.execute(SIMILARITY_SQL, {"emb": e, "id": id_}).fetchone()[0]
            for e in query_embeddings
        )
        results.append(SearchResult(*rows[id_], similarity=similarity, score=scores[id_]))
    return results


def hybrid_search(
    conn,
    question: str,
    query_embedding,
    limit: int = 5,
    topic: str | None = None,
    *,
    common_share: float | None = None,
    semantic_weight: float = SEMANTIC_WEIGHT,
) -> list[SearchResult]:
    """Semantic + keyword search merged with Reciprocal Rank Fusion, best first.

    common_share and semantic_weight are tuning knobs, compared with
    `python -m copilot.compare_search`.
    """
    return hybrid_search_multi(
        conn,
        [question],
        [query_embedding],
        limit,
        topic,
        common_share=common_share,
        semantic_weight=semantic_weight,
    )


def search_question(
    conn,
    question: str,
    embed: Callable[[list[str]], list],
    translate: Callable[[str], str] | None = None,
    limit: int = 5,
    topic: str | None = None,
) -> list[SearchResult]:
    """Search for a user's question; English questions are also searched in German.

    If the translation fails (Groq busy, no key), we simply search with the original:
    a translation helps the search but is never required for an answer.
    """
    wordings = [question]
    if translate is not None and detect_language(question) == "en":
        try:
            german = translate(question).strip()
        except Exception as exc:  # noqa: BLE001 - any failure: fall back to the original
            log.warning("translation skipped: %s", exc)
        else:
            if german and german.lower() != question.lower():
                wordings.append(german)
    return hybrid_search_multi(conn, wordings, embed(wordings), limit, topic)

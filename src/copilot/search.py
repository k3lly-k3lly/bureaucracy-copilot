"""Finding the chunks that answer a question.

Two ways of searching, each good at something different:

* Semantic (vector) search finds passages with the same MEANING, even across languages:
  "register my address" finds "Wohnsitz anmelden".
* Keyword (full-text) search finds passages containing the exact WORDS, which matters for
  specific terms like "Kaution", "Sperrkonto" or "§ 551" that meaning-search can blur.

hybrid_search() runs both and merges the two rankings with Reciprocal Rank Fusion (RRF).
"""

import re
from dataclasses import dataclass

RRF_K = 60  # standard constant: dampens the influence of exact rank positions
CANDIDATES = 20  # how many results each method contributes before merging
# Meaning-search counts double in the merge. Chosen with `python -m copilot.compare_search`
# (Nov 28, 49 questions with evidence): the answer passage was in the top 5 for 76% of
# questions, vs 73% with equal weights. Skipping common keywords did not help (69-71%).
SEMANTIC_WEIGHT = 2.0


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


HYBRID_SQL = """
WITH
query AS (
    SELECT %(tsq)s::tsquery AS tsq
),
semantic AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> %(emb)s::vector) AS rank,
           %(semantic_weight)s::float8 AS weight
    FROM chunks
    WHERE %(topic)s::text IS NULL OR topic = %(topic)s
    ORDER BY embedding <=> %(emb)s::vector
    LIMIT %(candidates)s
),
keyword AS (
    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(search_tsv, query.tsq) DESC) AS rank,
           1.0::float8 AS weight
    FROM chunks, query
    WHERE search_tsv @@ query.tsq
      AND (%(topic)s::text IS NULL OR topic = %(topic)s)
    ORDER BY ts_rank_cd(search_tsv, query.tsq) DESC
    LIMIT %(candidates)s
),
fused AS (
    -- Reciprocal Rank Fusion: each list adds weight / (k + rank). A chunk ranked well by
    -- BOTH methods collects two contributions and rises to the top.
    SELECT id, sum(weight / (%(k)s + rank)) AS score
    FROM (SELECT * FROM semantic UNION ALL SELECT * FROM keyword) AS both_lists
    GROUP BY id
)
SELECT c.id, c.url, c.topic, c.section, c.text,
       1 - (c.embedding <=> %(emb)s::vector) AS similarity,
       fused.score::float8 AS score
FROM fused
JOIN chunks AS c USING (id)
ORDER BY fused.score DESC
LIMIT %(limit)s
"""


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
    params = {
        "tsq": keyword_query(conn, question, common_share),
        "semantic_weight": semantic_weight,
        "emb": query_embedding,
        "topic": topic,
        "candidates": CANDIDATES,
        "k": RRF_K,
        "limit": limit,
    }
    rows = conn.execute(HYBRID_SQL, params).fetchall()
    return [SearchResult(*row) for row in rows]

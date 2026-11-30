"""Check that Jina's API gives the same embeddings as our local model, before switching.

    uv run python -m copilot.check_jina

1. Vectors: embeds the eval questions and 10 passages both locally and through Jina's API,
   and prints how similar each pair is (cosine 1.00 = identical direction).
2. Search: for the questions with evidence, searches the database once with the local and
   once with the Jina question embedding, and compares how often the answer passage is in
   the top 5. The passages in the database stay the locally embedded ones, exactly as on
   the server.

Uses about 15,000 of your free Jina tokens. Needs JINA_API_KEY in .env and the database.
"""

import json
from pathlib import Path

import numpy as np

from copilot.config import get_settings
from copilot.embed import embed_texts, jina_embedder, text_for_embedding
from copilot.evaluate import QUESTIONS_FILE, evidence_rank, load_questions

CHUNKS_FILE = Path("data/processed/chunks.jsonl")


def cosine_pairs(a: list[list[float]], b: list[list[float]]) -> np.ndarray:
    x, y = np.array(a), np.array(b)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    y /= np.linalg.norm(y, axis=1, keepdims=True)
    return (x * y).sum(axis=1)


def main() -> None:
    from copilot.db import connect
    from copilot.search import hybrid_search

    settings = get_settings()
    if not settings.jina_api_key:
        raise SystemExit("JINA_API_KEY is not set in .env (free key: https://jina.ai/embeddings)")
    jina = jina_embedder(settings.jina_api_key)

    questions = load_questions(QUESTIONS_FILE)
    lines = CHUNKS_FILE.read_text("utf-8").splitlines()
    passages = [text_for_embedding(json.loads(line)) for line in lines[::44][:10]]
    texts = [q.question for q in questions] + passages

    print(f"1. Same vectors? Embedding {len(texts)} texts locally and through Jina...")
    local, remote = embed_texts(texts), jina(texts)
    cos = cosine_pairs(local, remote)
    print(f"   cosine local vs Jina: min {cos.min():.4f}  median {np.median(cos):.4f}")

    print("\n2. Same search results? (passages in the database are the local ones)")
    with_evidence = [q for q in questions if q.evidence and not q.should_refuse]
    by_question = {q.question: i for i, q in enumerate(questions)}
    found = {"local": 0, "jina": 0}
    with connect(settings.database_url) as conn:
        for q in with_evidence:
            i = by_question[q.question]
            for name, vectors in (("local", local), ("jina", remote)):
                results = hybrid_search(conn, q.question, vectors[i], limit=5)
                if evidence_rank(q.evidence, [r.text for r in results]):
                    found[name] += 1
    n = len(with_evidence)
    print(f"   answer passage in top 5: local {found['local']}/{n}, Jina {found['jina']}/{n}")

    ok = cos.min() > 0.99 and found["jina"] >= found["local"] - 1
    print("\nResult:", "safe to switch." if ok else "NOT the same: don't switch yet.")


if __name__ == "__main__":
    main()

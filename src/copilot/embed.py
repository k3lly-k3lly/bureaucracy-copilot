"""Turn text into embeddings: lists of numbers that capture what the text MEANS.

Two texts with similar meaning get vectors that point in a similar direction,
even if they share no words, and even if one is English and the other German.
"""

from functools import lru_cache

# Chosen in Week 4 with `python -m copilot.compare_models`: on our eval questions it put the
# right page in the top 5 for 92% of questions, in English AND German. The previous model
# (paraphrase-multilingual-MiniLM-L12-v2, 384 dims) often failed to match an English
# question to a German page.
MODEL_NAME = "jinaai/jina-embeddings-v2-base-de"
EMBEDDING_DIM = 768


def text_for_embedding(chunk: dict) -> str:
    """Put the page title and section heading in front of the chunk text.

    "It is free of charge." means little alone; with its heading in front
    ("Wohnsitz anmelden > Gebühren") the model knows WHAT is free of charge.
    """
    parts = [chunk.get("title", "").strip(), chunk.get("section", "").strip()]
    header = " > ".join(p for p in parts if p)
    return f"{header}\n{chunk['text']}" if header else chunk["text"]


@lru_cache(maxsize=1)
def get_model():
    """Load the model once and reuse it. The first run downloads it (~640 MB).

    With EMBEDDING_MODEL_PATH set (e.g. models/jina-de-int8, made by copilot.quantize),
    the same model is loaded from that folder instead: the smaller 8-bit version that fits
    on a free 512 MB server.
    """
    from fastembed import TextEmbedding

    from copilot.config import get_settings

    path = get_settings().embedding_model_path
    if path:
        return TextEmbedding(MODEL_NAME, specific_model_path=path)
    return TextEmbedding(MODEL_NAME)


def embed_texts(texts: list[str]) -> list[list[float]]:
    """One embedding (EMBEDDING_DIM floats) per text, in the same order.

    fastembed returns numpy arrays lazily; .tolist() turns each into a plain list.
    """
    return [vector.tolist() for vector in get_model().embed(texts)]


# --- Embedding through Jina's API ---------------------------------------------------------------
# The full model needs ~1 GB of memory; the free server has 512 MB, and 8-bit versions lost
# half the search quality (see copilot/quantize.py). So on the server, questions are embedded
# by Jina's API, which runs the same model. Passages are still embedded locally at
# `ingest load`. `python -m copilot.check_jina` checks both give the same vectors.

JINA_URL = "https://api.jina.ai/v1/embeddings"
JINA_MODEL = "jina-embeddings-v2-base-de"


def jina_embedder(api_key: str, client=None):
    """An embed function like embed_texts, but computed by Jina's API (no model in memory)."""
    import httpx

    http = client or httpx.Client(timeout=20.0)

    def embed(texts: list[str]) -> list[list[float]]:
        response = http.post(
            JINA_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": JINA_MODEL, "input": texts},
        )
        if response.is_error:
            raise httpx.HTTPStatusError(
                f"Jina returned {response.status_code}: {response.text[:300]}",
                request=response.request,
                response=response,
            )
        data = sorted(response.json()["data"], key=lambda item: item["index"])
        return [item["embedding"] for item in data]

    return embed

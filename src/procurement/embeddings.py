"""Embedding and reranking models.

PyTorch is imported only when a model is used: it crashes if LightGBM shares its process, and
several commands and tests need this module's callers but not the models.
"""

from functools import lru_cache
from threading import RLock

MODEL = "BAAI/bge-small-en-v1.5"
RERANKER = "cross-encoder/ms-marco-MiniLM-L6-v2"
# The API answers requests on several threads, and the Mac's GPU must serve one at a time.
GPU = RLock()
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def device() -> str:
    import torch

    return "mps" if torch.backends.mps.is_available() else "cpu"


@lru_cache(maxsize=1)
def model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODEL, device=device())


def embed(texts: list[str]) -> list:
    with GPU:
        return list(model().encode(texts, batch_size=32, normalize_embeddings=True))


def embed_query(text: str):
    return embed([QUERY_PREFIX + text])[0]


@lru_cache(maxsize=1)
def reranker():
    from sentence_transformers import CrossEncoder

    return CrossEncoder(RERANKER, device=device(), max_length=384)


def relevance(pairs: list[tuple[str, str]]) -> list[float]:
    """Score how well each passage answers its query, from 0 to 1."""
    if not pairs:
        return []
    import torch

    with GPU:
        scores = reranker().predict(pairs, batch_size=64, activation_fn=torch.nn.Sigmoid())
    return [float(score) for score in scores]

from functools import lru_cache

import torch
from sentence_transformers import CrossEncoder, SentenceTransformer

MODEL = "BAAI/bge-small-en-v1.5"
RERANKER = "cross-encoder/ms-marco-MiniLM-L6-v2"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


@lru_cache(maxsize=1)
def model() -> SentenceTransformer:
    return SentenceTransformer(MODEL, device="mps" if torch.backends.mps.is_available() else "cpu")


def embed(texts: list[str]) -> list:
    return list(model().encode(texts, batch_size=32, normalize_embeddings=True))


def embed_query(text: str):
    return embed([QUERY_PREFIX + text])[0]


@lru_cache(maxsize=1)
def reranker() -> CrossEncoder:
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    return CrossEncoder(RERANKER, device=device, max_length=384)


def relevance(pairs: list[tuple[str, str]]) -> list[float]:
    """Score how well each passage answers its query, from 0 to 1."""
    if not pairs:
        return []
    scores = reranker().predict(pairs, batch_size=64, activation_fn=torch.nn.Sigmoid())
    return [float(score) for score in scores]

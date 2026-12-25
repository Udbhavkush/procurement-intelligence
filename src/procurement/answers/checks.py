"""Decide whether each claim the language model wrote is backed by the passages it cites."""

import re
from functools import lru_cache

from ..embeddings import GPU, device

SUPPORT_MODEL = "cross-encoder/nli-deberta-v3-base"
MIN_SUPPORT = 0.5
# The model misses facts buried in a long passage, so it reads one sentence, then three, at a time.
WINDOW_SENTENCES = (1, 3)
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
ACRONYM = re.compile(r"\b[A-Z][A-Z&-]*[A-Z]\b")
NAME = re.compile(r"(?<=[a-z,;'’] )[A-Z][\w-]+")
NUMBER_WORDS = {
    word: str(value)
    for value, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}


@lru_cache(maxsize=1)
def support_model():
    from sentence_transformers import CrossEncoder

    return CrossEncoder(SUPPORT_MODEL, device=device(), max_length=512)


def windows(text: str) -> list[str]:
    # Not split at semicolons, which would separate a list from the words that introduce it.
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(text.split()))
    found = []
    for size in WINDOW_SENTENCES:
        last = max(1, len(sentences) - size + 1)
        found += [" ".join(sentences[i : i + size]) for i in range(last)]
    return list(dict.fromkeys(found))


def support(source: str, text: str, claim: str) -> float:
    """How strongly any part of a passage states the claim, from 0 to 1."""
    import torch

    pairs = [(f"{source} {window}", claim) for window in windows(text)]
    with GPU:
        model = support_model()
        scores = model.predict(pairs, activation_fn=torch.nn.Softmax(dim=-1))
    entailment = model.model.config.label2id["entailment"]
    return max(float(row[entailment]) for row in scores)


def numbers(text: str) -> set[str]:
    digits = {n.replace(",", "").rstrip(".") for n in NUMBER.findall(text)}
    words = {NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in NUMBER_WORDS}
    return digits | words


def missing_numbers(claim: str, sources: list[str]) -> set[str]:
    claimed = {n.replace(",", "") for n in NUMBER.findall(claim)}
    return claimed - set().union(*(numbers(source) for source in sources))


def missing_names(claim: str, sources: list[str]) -> set[str]:
    """Names and acronyms the sources never mention, often borrowed from the question."""
    names = set(ACRONYM.findall(claim)) | set(NAME.findall(claim))
    known = " ".join(sources).lower()
    return {name for name in names if name.lower().removesuffix("'s") not in known}

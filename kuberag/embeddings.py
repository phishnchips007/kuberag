"""Turn text into embedding vectors with the OpenAI API (a paid call)."""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache

from kuberag.config import settings
from kuberag.credentials import get_credential


@cache
def openai_client():
    from openai import OpenAI

    return OpenAI(api_key=get_credential("OPENAI_API_KEY"))


def embed(texts: list[str]) -> list[list[float]]:
    """One vector per input text, in input order."""
    if not texts:
        return []
    cfg = settings()
    response = openai_client().embeddings.create(
        model=cfg.embedding_model,
        input=texts,
        dimensions=cfg.embedding_dimensions,
        encoding_format="float",
    )
    return [item.embedding for item in sorted(response.data, key=lambda item: item.index)]


def to_pgvector(values: Iterable[float]) -> str:
    """Format a vector as pgvector's text literal, e.g. "[0.1,0.2]"."""
    return "[" + ",".join(str(float(value)) for value in values) + "]"

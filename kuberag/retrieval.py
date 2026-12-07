"""Retrieval: find the stored chunks closest in meaning to a question."""

from __future__ import annotations

from typing import Any

from kuberag import embeddings, store

MAX_TOP_K = 10


def retrieve(question: str, top_k: int) -> list[dict[str, Any]]:
    query_vector = embeddings.to_pgvector(embeddings.embed([question])[0])
    k = max(1, min(int(top_k), MAX_TOP_K))
    with store.connect() as connection:
        variant = store.schema_variant(store.table_columns(connection))
        return store.nearest_chunks(connection, variant, query_vector, k)

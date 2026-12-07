"""Runtime settings, read once from environment variables.

Nothing secret lives here: credentials are handled in `credentials.py`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import cache


@dataclass(frozen=True)
class Settings:
    bucket: str
    prefix: str
    table: str
    embedding_model: str
    embedding_dimensions: int
    answer_model: str
    top_k: int
    min_similarity: float
    max_chunk_chars: int
    chunk_overlap_chars: int


@cache
def settings() -> Settings:
    return Settings(
        bucket=os.getenv("RUNBOOK_BUCKET", "kuberag-runbooks-01"),
        prefix=os.getenv("RUNBOOK_PREFIX", "runbooks/"),
        table=os.getenv("RUNBOOK_TABLE", "runbook_chunks"),
        embedding_model=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        embedding_dimensions=int(os.getenv("OPENAI_EMBEDDING_DIMENSIONS", "1536")),
        answer_model=os.getenv("OPENAI_ANSWER_MODEL", "gpt-4.1-mini"),
        top_k=int(os.getenv("RAG_TOP_K", "4")),
        min_similarity=float(os.getenv("RAG_MIN_SIMILARITY", "0.20")),
        max_chunk_chars=int(os.getenv("MAX_CHUNK_CHARS", "3500")),
        chunk_overlap_chars=int(os.getenv("CHUNK_OVERLAP_CHARS", "350")),
    )

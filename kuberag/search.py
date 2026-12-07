"""The three first-stage retrievers compared in the lab, on the `lab_chunks` table.

* vector  - semantic: cosine distance between the question's embedding and each chunk's.
* keyword - lexical: Postgres full-text search, ranked by ts_rank_cd.
* hybrid  - both lists merged with Reciprocal Rank Fusion (RRF).

Every result keeps the scores and ranks that produced it, so the Retrieval
Inspector can show *why* a chunk was chosen. Scores from different methods are
on different scales and none of them is a probability of being correct.
"""

from __future__ import annotations

import dataclasses
import time
from dataclasses import dataclass
from typing import Any

RRF_K = 60  # the constant from the original RRF paper; dampens the effect of top ranks
CANDIDATES = 50  # how many results each retriever contributes before fusion


@dataclass
class Hit:
    chunk_id: int
    doc_id: str
    chunk_index: int
    section: str
    content: str
    vector_similarity: float | None = None  # 1 - cosine distance
    vector_rank: int | None = None
    keyword_score: float | None = None  # ts_rank_cd
    keyword_rank: int | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None


def hit_dict(hit: Hit) -> dict:
    """The hit's identity and every score, for result files and the Inspector."""
    return {
        "chunk_id": hit.chunk_id,
        "doc_id": hit.doc_id,
        "section": hit.section,
        "vector_similarity": hit.vector_similarity,
        "vector_rank": hit.vector_rank,
        "keyword_score": hit.keyword_score,
        "keyword_rank": hit.keyword_rank,
        "rrf_score": hit.rrf_score,
        "rerank_score": hit.rerank_score,
    }


def _row_hit(row: tuple) -> Hit:
    chunk_id, doc_id, chunk_index, section, content = row[:5]
    return Hit(chunk_id, doc_id, chunk_index, section, content)


def vector_search(conn: Any, chunking: str, query_vector: str, k: int = CANDIDATES) -> list[Hit]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, doc_id, chunk_index, section, content,
                   1 - (embedding <=> %(q)s::vector) AS similarity
            FROM lab_chunks
            WHERE chunking = %(chunking)s
            ORDER BY embedding <=> %(q)s::vector
            LIMIT %(k)s
            """,
            {"q": query_vector, "chunking": chunking, "k": k},
        )
        hits = []
        for rank, row in enumerate(cur.fetchall(), start=1):
            hit = _row_hit(row)
            hit.vector_similarity, hit.vector_rank = float(row[5]), rank
            hits.append(hit)
        return hits


# The question is turned into English lexemes (lower-cased, stemmed, stop words
# removed) and OR-ed together: a chunk matches if it shares any meaningful word,
# and ts_rank_cd rewards chunks that contain more of them, closer together.
# plainto_tsquery would AND every word, so a long pasted error message would
# match nothing. The lexemes are already stemmed, hence the 'simple' config.
KEYWORD_SQL = """
WITH q AS (
    SELECT to_tsquery('simple', string_agg(quote_literal(lexeme), ' | ')) AS query
    FROM unnest(tsvector_to_array(to_tsvector('english', %(text)s))) AS lexeme
)
SELECT c.id, c.doc_id, c.chunk_index, c.section, c.content, ts_rank_cd(c.tsv, q.query) AS score
FROM lab_chunks c, q
WHERE c.chunking = %(chunking)s AND q.query IS NOT NULL AND c.tsv @@ q.query
ORDER BY score DESC, c.id
LIMIT %(k)s
"""


def keyword_search(conn: Any, chunking: str, text: str, k: int = CANDIDATES) -> list[Hit]:
    with conn.cursor() as cur:
        cur.execute(KEYWORD_SQL, {"text": text, "chunking": chunking, "k": k})
        hits = []
        for rank, row in enumerate(cur.fetchall(), start=1):
            hit = _row_hit(row)
            hit.keyword_score, hit.keyword_rank = float(row[5]), rank
            hits.append(hit)
        return hits


def rrf_fuse(*ranked_lists: list[Hit], k: int = RRF_K) -> list[Hit]:
    """Reciprocal Rank Fusion: score = sum over lists of 1 / (k + rank).

    It uses only ranks, never raw scores, so cosine similarities and ts_rank
    values (which live on unrelated scales) can be combined without tuning.
    """
    merged: dict[int, Hit] = {}
    for hits in ranked_lists:
        for rank, hit in enumerate(hits, start=1):
            target = merged.setdefault(hit.chunk_id, dataclasses.replace(hit))
            for name in ("vector_similarity", "vector_rank", "keyword_score", "keyword_rank"):
                if getattr(hit, name) is not None:
                    setattr(target, name, getattr(hit, name))
            target.rrf_score = (target.rrf_score or 0.0) + 1.0 / (k + rank)
    return sorted(merged.values(), key=lambda h: (-(h.rrf_score or 0.0), h.chunk_id))


@dataclass
class Timed:
    hits: list[Hit]
    ms: dict[str, float]


def hybrid_search(conn: Any, chunking: str, text: str, query_vector: str) -> Timed:
    start = time.perf_counter()
    vector_hits = vector_search(conn, chunking, query_vector)
    mid = time.perf_counter()
    keyword_hits = keyword_search(conn, chunking, text)
    end = time.perf_counter()
    fused = rrf_fuse(vector_hits, keyword_hits)
    return Timed(
        fused,
        {
            "vector_sql_ms": (mid - start) * 1000,
            "keyword_sql_ms": (end - mid) * 1000,
            "fuse_ms": (time.perf_counter() - end) * 1000,
        },
    )

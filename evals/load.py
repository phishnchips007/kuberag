"""Load the runbook corpus into the Neon lab branch, for both chunking strategies.

    uv run --env-file .env python -m evals.load

Embedding calls are cached in evals/.cache, so re-running costs nothing unless
the runbooks change. The lab table is rebuilt from scratch on every run.
"""

from __future__ import annotations

import sys
from pathlib import Path

from evals import db, openai_io
from kuberag.corpus import CHUNKINGS, chunk_runbook, load_runbooks
from kuberag.embeddings import to_pgvector

SCHEMA = Path(__file__).parent.parent / "sql" / "lab_schema.sql"


def main() -> int:
    runbooks = load_runbooks()
    chunks = [
        (chunking, chunk)
        for runbook in runbooks
        for chunking in CHUNKINGS
        for chunk in chunk_runbook(runbook, chunking)
    ]
    cache = openai_io.EmbeddingCache()
    vectors = cache.embed_many(openai_io.client(), [chunk.embedding_text() for _, chunk in chunks])

    with db.connect() as conn, conn.cursor() as cur:
        cur.execute(SCHEMA.read_text())
        cur.execute("TRUNCATE lab_chunks RESTART IDENTITY")
        cur.executemany(
            """
            INSERT INTO lab_chunks (chunking, doc_id, chunk_index, title, section, content, embedding)
            VALUES (%s, %s, %s, %s, %s, %s, %s::vector)
            """,
            [
                (chunking, c.doc_id, c.chunk_index, c.title, c.section,
                 c.content, to_pgvector(v["vector"]))
                for (chunking, c), v in zip(chunks, vectors, strict=True)
            ],
        )  # fmt: skip
        cur.execute(
            "SELECT chunking, count(*), count(DISTINCT doc_id) FROM lab_chunks GROUP BY 1 ORDER BY 1"
        )
        summary = cur.fetchall()

    for chunking, count, docs in summary:
        print(f"{chunking:>9}: {count} chunks from {docs} runbooks")
    paid = cache.paid_tokens
    print(
        f"embedding tokens paid this run: {paid} (${openai_io.cost_usd(openai_io.EMBED_MODEL, paid):.5f})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

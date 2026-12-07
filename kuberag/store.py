"""Neon Postgres + pgvector access.

Two table layouts exist:

* "legacy"   – id, filename, content, embedding  (what the live Neon table uses today)
* "enhanced" – sql/schema.sql: source_key, source_etag, chunk_index, metadata, ...
               (written but never applied; adds ETag-based "skip unchanged file")

Every function detects which one it is talking to, so the same code runs on both
until the schema is migrated.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from kuberag.config import settings
from kuberag.credentials import get_credential

Variant = Literal["enhanced", "legacy", "unsupported"]

ENHANCED_COLUMNS = ("source_key", "source_etag", "chunk_index", "content", "embedding", "metadata")
LEGACY_COLUMNS = ("filename", "content", "embedding")


def connect():
    import psycopg

    return psycopg.connect(get_credential("DATABASE_URL"), connect_timeout=8)


def table_name() -> str:
    """The table name is put into SQL text, so only allow letters, digits and underscores."""
    table = settings().table
    if not table.replace("_", "").isalnum():
        raise ValueError("RUNBOOK_TABLE must contain only letters, numbers, and underscores")
    return table


def table_columns(connection: Any) -> dict[str, str]:
    """Column name -> SQL type, e.g. {"embedding": "vector(1536)"}."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod)
            FROM pg_catalog.pg_attribute a
            JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = current_schema()
              AND c.relname = %s
              AND a.attnum > 0
              AND NOT a.attisdropped
            ORDER BY a.attnum
            """,
            (table_name(),),
        )
        return dict(cursor.fetchall())


def schema_variant(columns: dict[str, str]) -> Variant:
    if all(name in columns for name in ENHANCED_COLUMNS):
        return "enhanced"
    if all(name in columns for name in LEGACY_COLUMNS):
        return "legacy"
    return "unsupported"


def _require(variant: Variant) -> Variant:
    if variant == "unsupported":
        raise RuntimeError(f"Table {table_name()} does not match a supported KubeRAG schema")
    return variant


def has_version(connection: Any, variant: Variant, key: str, etag: str) -> bool:
    """True if this exact file version is already stored. Only the enhanced layout can tell."""
    if variant != "enhanced":
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT EXISTS(SELECT 1 FROM {table_name()} WHERE source_key = %s AND source_etag = %s)",
            (key, etag),
        )
        return bool(cursor.fetchone()[0])


def replace_chunks(
    connection: Any,
    variant: Variant,
    *,
    bucket: str,
    key: str,
    etag: str,
    chunks: list[str],
    vectors: list[str],
) -> None:
    """Delete every stored chunk of `key`, then insert the new ones (one transaction)."""
    table = table_name()
    with connection.cursor() as cursor:
        if _require(variant) == "enhanced":
            cursor.execute(f"DELETE FROM {table} WHERE source_key = %s", (key,))
            metadata = json.dumps({"bucket": bucket, "key": key})
            cursor.executemany(
                f"""
                INSERT INTO {table}
                    (source_key, source_etag, chunk_index, content, embedding, metadata)
                VALUES (%s, %s, %s, %s, %s::vector, %s::jsonb)
                """,
                [
                    (key, etag, index, content, vector, metadata)
                    for index, (content, vector) in enumerate(zip(chunks, vectors, strict=True))
                ],
            )
        else:
            cursor.execute(f"DELETE FROM {table} WHERE filename = %s", (key,))
            cursor.executemany(
                f"INSERT INTO {table} (filename, content, embedding) VALUES (%s, %s, %s::vector)",
                [(key, content, vector) for content, vector in zip(chunks, vectors, strict=True)],
            )


def nearest_chunks(connection: Any, variant: Variant, query_vector: str, k: int) -> list[dict]:
    """The k chunks closest to the query by cosine distance (pgvector's `<=>`).

    `<=>` returns cosine *distance* (0 = same direction); we report
    similarity = 1 - distance. It is a ranking signal, not a confidence score.
    """
    enhanced = _require(variant) == "enhanced"
    id_columns = "source_key, chunk_index" if enhanced else "filename, id"
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT {id_columns}, content, 1 - (embedding <=> %s::vector) AS similarity
            FROM {table_name()}
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """,
            (query_vector, query_vector, k),
        )
        return [
            {
                "source_key": row[0],
                "chunk_index": row[1],
                "content": row[2],
                "similarity": float(row[3]),
            }
            for row in cursor.fetchall()
        ]


def check_schema() -> dict[str, Any]:
    """Report which layout the table uses, without exposing credentials or row data."""
    dims = settings().embedding_dimensions
    with connect() as connection:
        actual = table_columns(connection)
    required = {
        "source_key": "text",
        "source_etag": "text",
        "chunk_index": "integer",
        "content": "text",
        "embedding": f"vector({dims})",
        "metadata": "jsonb",
    }
    enhanced = all(actual.get(name) == expected for name, expected in required.items())
    legacy = (
        actual.get("filename") == "text"
        and actual.get("content") == "text"
        and actual.get("embedding") == f"vector({dims})"
    )
    variant = "enhanced" if enhanced else "legacy" if legacy else "unsupported"
    return {
        "table": table_name(),
        "valid": enhanced or legacy,
        "schema_variant": variant,
        "columns": actual,
    }

"""Ingestion: an S3 upload event becomes embedded chunks in Postgres."""

from __future__ import annotations

from functools import cache
from typing import Any
from urllib.parse import unquote_plus

from kuberag import embeddings, store
from kuberag.chunking import chunk_markdown
from kuberag.config import settings


@cache
def _s3_client():
    import boto3

    return boto3.client("s3")


def ingest_object(bucket: str, key: str, etag: str | None = None) -> dict[str, Any]:
    cfg = settings()
    if bucket != cfg.bucket or not key.startswith(cfg.prefix) or not key.lower().endswith(".md"):
        return {"key": key, "status": "ignored"}

    response = _s3_client().get_object(Bucket=bucket, Key=key)
    text = response["Body"].read().decode("utf-8")
    effective_etag = (etag or response.get("ETag") or "").strip('"')
    chunks = chunk_markdown(text)
    if not chunks:
        return {"key": key, "status": "ignored-empty"}

    with store.connect() as connection:
        variant = store.schema_variant(store.table_columns(connection))
        if store.has_version(connection, variant, key, effective_etag):
            return {"key": key, "status": "unchanged"}
        vectors = [embeddings.to_pgvector(v) for v in embeddings.embed(chunks)]
        store.replace_chunks(
            connection,
            variant,
            bucket=bucket,
            key=key,
            etag=effective_etag,
            chunks=chunks,
            vectors=vectors,
        )
    return {"key": key, "status": "ingested", "chunks": len(chunks)}


def ingest_s3_event(event: dict[str, Any]) -> list[dict[str, Any]]:
    results = []
    for record in event.get("Records", []):
        if record.get("eventSource") != "aws:s3":
            continue
        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])  # S3 encodes spaces as "+"
        etag = record["s3"]["object"].get("eTag")
        results.append(ingest_object(bucket, key, etag))
    return results

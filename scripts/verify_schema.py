#!/usr/bin/env python3
"""Verify the live pgvector table without printing the connection string."""

from __future__ import annotations

import json
import os
import sys

import boto3
import psycopg

REQUIRED = {
    "source_key": "text",
    "source_etag": "text",
    "chunk_index": "integer",
    "content": "text",
    "embedding": "vector(1536)",
    "metadata": "jsonb",
}


def database_url() -> str:
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    secret_id = os.getenv("DATABASE_URL_SECRET_ID")
    if not secret_id:
        raise RuntimeError("Set DATABASE_URL_SECRET_ID (preferred) or DATABASE_URL (local only)")
    value = boto3.client("secretsmanager").get_secret_value(SecretId=secret_id)["SecretString"]
    json_key = os.getenv("DATABASE_URL_SECRET_JSON_KEY")
    return json.loads(value)[json_key] if json_key else value


def main() -> int:
    table = os.getenv("RUNBOOK_TABLE", "runbook_chunks")
    if not table.replace("_", "").isalnum():
        raise ValueError("Unsafe RUNBOOK_TABLE")
    with (
        psycopg.connect(database_url(), connect_timeout=8) as connection,
        connection.cursor() as cursor,
    ):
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
            (table,),
        )
        actual = dict(cursor.fetchall())

    missing = {
        name: expected for name, expected in REQUIRED.items() if actual.get(name) != expected
    }
    if missing:
        print(
            json.dumps(
                {"table": table, "valid": False, "actual": actual, "required": REQUIRED}, indent=2
            )
        )
        return 1
    print(json.dumps({"table": table, "valid": True, "columns": actual}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

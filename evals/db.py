"""Connection to the Neon *lab* branch, with a guard against touching production."""

from __future__ import annotations

import os
from urllib.parse import urlparse


def lab_database_url() -> str:
    lab = os.getenv("LAB_DATABASE_URL")
    if not lab:
        raise RuntimeError(
            "LAB_DATABASE_URL is not set. Create a Neon branch named 'lab', add its "
            "connection string to .env, and run with `uv run --env-file .env ...`"
        )
    production = os.getenv("DATABASE_URL")
    if production:
        same_url = lab == production
        same_host = urlparse(lab).hostname == urlparse(production).hostname
        if same_url or same_host:
            raise RuntimeError(
                "LAB_DATABASE_URL points at the same Neon endpoint as DATABASE_URL "
                "(the deployed Lambda's database). Use the lab branch's own connection string."
            )
    return lab


def connect():
    import psycopg

    return psycopg.connect(lab_database_url(), connect_timeout=10)

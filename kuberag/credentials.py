"""Credential lookup: AWS Secrets Manager in the cloud, a direct env var for local work.

In Lambda only the secret *names* are in the environment (for example
`OPENAI_API_KEY_SECRET_ID=kuberag/openai-api-key`); the values are fetched at
runtime and cached for the life of the warm container. Values are never logged.
"""

from __future__ import annotations

import json
import os
from functools import cache


@cache
def _secrets_client():
    import boto3

    return boto3.client("secretsmanager")


@cache
def _read_secret(secret_id: str, json_key: str | None) -> str:
    value = _secrets_client().get_secret_value(SecretId=secret_id).get("SecretString")
    if not value:
        raise RuntimeError(f"Secret {secret_id!r} does not contain a SecretString")
    if json_key:
        value = json.loads(value).get(json_key)
        if not value:
            raise RuntimeError(f"Secret {secret_id!r} does not contain key {json_key!r}")
    return value


def get_credential(name: str) -> str:
    """Return `name` (e.g. OPENAI_API_KEY) from the env, else from its Secrets Manager secret."""
    direct = os.getenv(name)
    if direct:
        return direct
    secret_id = os.getenv(f"{name}_SECRET_ID")
    if secret_id:
        return _read_secret(secret_id, os.getenv(f"{name}_SECRET_JSON_KEY"))
    raise RuntimeError(
        f"Configure {name}_SECRET_ID; {name} is supported only for local development"
    )

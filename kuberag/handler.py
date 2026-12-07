"""AWS Lambda entry point. One function serves two kinds of event:

* an S3 "object created" event  -> ingest the uploaded runbook
* a JSON request {"question": ..., "top_k": 4} or {"action": "schema_check"}
  (direct invoke, or an API-Gateway-style event with a JSON `body`)
"""

from __future__ import annotations

import json
import logging
from typing import Any

from kuberag import generation, ingest, store
from kuberag.config import settings

LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)


def _json_response(status: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }


def _request_payload(event: dict[str, Any]) -> dict[str, Any]:
    body = event.get("body")
    if isinstance(body, str):
        return json.loads(body or "{}")
    if isinstance(body, dict):
        return body
    return event


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("Records"):
        results = ingest.ingest_s3_event(event)
        LOGGER.info("Processed %d S3 record(s)", len(results))
        return _json_response(200, {"results": results})

    try:
        payload = _request_payload(event)
    except json.JSONDecodeError:
        return _json_response(400, {"error": "body must be JSON"})

    if payload.get("action") == "schema_check":
        return _json_response(200, store.check_schema())

    question = str(payload.get("question", "")).strip()
    if not question:
        return _json_response(400, {"error": "question is required"})
    try:
        top_k = int(payload.get("top_k", settings().top_k))
    except (TypeError, ValueError):
        return _json_response(400, {"error": "top_k must be an integer"})

    return _json_response(200, generation.answer_question(question, top_k))

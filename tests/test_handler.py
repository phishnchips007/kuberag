"""Ported from the MVP's 6 unit tests, plus input validation. No network, no paid calls."""

import json

import lambda_function
from kuberag import generation, handler, ingest, retrieval, store


def test_shim_exposes_handler():
    assert lambda_function.lambda_handler is handler.lambda_handler


def test_s3_event_decodes_key_and_uses_event_etag(monkeypatch):
    calls = []
    monkeypatch.setattr(
        ingest,
        "ingest_object",
        lambda bucket, key, etag=None: calls.append((bucket, key, etag)) or {"status": "ok"},
    )
    event = {
        "Records": [
            {
                "eventSource": "aws:s3",
                "s3": {
                    "bucket": {"name": "kuberag-runbooks-01"},
                    "object": {"key": "runbooks/image+pull.md", "eTag": "abc123"},
                },
            }
        ]
    }
    response = handler.lambda_handler(event, None)
    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {"results": [{"status": "ok"}]}
    assert calls == [("kuberag-runbooks-01", "runbooks/image pull.md", "abc123")]


def test_non_s3_records_are_skipped():
    assert ingest.ingest_s3_event({"Records": [{"eventSource": "aws:sqs"}]}) == []


def test_non_runbook_object_is_ignored():
    assert ingest.ingest_object("kuberag-runbooks-01", "notes/readme.txt")["status"] == "ignored"
    assert ingest.ingest_object("other-bucket", "runbooks/a.md")["status"] == "ignored"


def test_query_requires_question():
    response = handler.lambda_handler({"body": json.dumps({})}, None)
    assert response["statusCode"] == 400


def test_bad_top_k_is_a_client_error():
    response = handler.lambda_handler({"question": "pod OOMKilled", "top_k": "four"}, None)
    assert response["statusCode"] == 400


def test_bad_json_body_is_a_client_error():
    assert handler.lambda_handler({"body": "{not json"}, None)["statusCode"] == 400


def test_question_reaches_generation(monkeypatch):
    seen = []
    monkeypatch.setattr(
        generation,
        "answer_question",
        lambda q, k: seen.append((q, k)) or {"answer": "a", "sources": []},
    )
    response = handler.lambda_handler({"body": {"question": " why OOM? ", "top_k": "2"}}, None)
    assert response["statusCode"] == 200
    assert seen == [("why OOM?", 2)]


def test_empty_retrieval_returns_grounded_fallback(monkeypatch):
    monkeypatch.setattr(retrieval, "retrieve", lambda question, top_k: [])
    result = generation.answer_question("What should I do?")
    assert "enough information" in result["answer"]
    assert result["sources"] == []


def test_low_similarity_matches_are_dropped(monkeypatch):
    weak = {"source_key": "runbooks/x.md", "chunk_index": 0, "content": "x", "similarity": 0.05}
    monkeypatch.setattr(retrieval, "retrieve", lambda question, top_k: [weak])
    assert generation.answer_question("unrelated")["sources"] == []


def test_schema_check_action(monkeypatch):
    monkeypatch.setattr(store, "check_schema", lambda: {"table": "runbook_chunks", "valid": True})
    response = handler.lambda_handler({"action": "schema_check"}, None)
    assert response["statusCode"] == 200
    assert json.loads(response["body"])["valid"] is True

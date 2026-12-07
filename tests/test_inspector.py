"""The Inspector's replay export: shape and safety, with no database."""

import json
import re
from pathlib import Path

from evals import export_inspector


def answer_record(qid, qtype, status, relevant):
    trace = {
        "candidates": [
            {
                "chunk_id": 7,
                "doc_id": "crashloop",
                "section": "Investigation",
                "vector_similarity": 0.612345678,
                "vector_rank": 1,
                "keyword_score": 0.5,
                "keyword_rank": 2,
                "rrf_score": 0.0325,
                "rerank_score": 10.0 if status == "answered" else 2.0,
            }
        ],
        "sources": [{"id": "S1", "chunk_id": 7, "content": "text"}] if status == "answered" else [],
        "status": status,
        "gate": "passed" if status == "answered" else "abstained before generation",
        "top_rerank_score": 10.0 if status == "answered" else 2.0,
        "answer": "Check logs [S1]." if status == "answered" else "I don't have a runbook",
        "checks": None,
        "ms": {"embed": 200.4, "rerank": 2900.6},
    }
    return {
        "id": qid,
        "split": "test",
        "type": qtype,
        "question": f"question {qid}",
        "relevant": relevant,
        "expected": "answer" if relevant else "abstain",
        "trace": trace,
        "judge": None,
        "outcome": {"unfamiliar_commands": [], "cost_usd": 0.0012},
    }


def retrieval_record(qid):
    runs = {
        f"section/{m}": {
            "docs": ["crashloop", "oomkilled"],
            "metrics": {"mrr@10": 1.0},
            "ms": 210.2,
            "top": [{"vector_similarity": 0.61}],
        }
        for m in export_inspector.METHODS
    }
    return {"id": qid, "runs": runs}


def summary():
    entry = {
        "test": {"n": 1, "recall@1": 1.0, "recall@5": 1.0, "mrr@10": 1.0},
        "latency_ms": {"p50": 210.0},
        "cost_usd_per_query": 0.00001,
    }
    return {f"section/{m}": entry for m in export_inspector.METHODS}


def build():
    retrieval = {
        "meta": {"results_file": "r.json", "embedding_model": "e", "rerank_model": "m"},
        "summary": summary(),
        "comparisons": [],
        "records": [retrieval_record("q001"), retrieval_record("q094")],
    }
    answers = {
        "meta": {"results_file": "a.json", "threshold": 7, "answer_model": "m"},
        "summary": {"test": {"answerable": {}}},
        "records": [
            answer_record("q001", "keyword", "answered", ["crashloop"]),
            answer_record("q094", "out_of_scope", "insufficient_evidence", []),
        ],
    }
    chunks = {7: {"doc": "crashloop", "section": "Investigation", "text": "text"}}
    return export_inspector.build(retrieval, answers, chunks, {"crashloop": "CrashLoopBackOff"})


def test_build_shapes_questions_for_replay():
    data = build()
    q = data["questions"][0]
    assert q["candidates"][0] == {
        "id": 7, "vs": 0.6123, "vr": 1, "ks": 0.5, "kr": 2, "rrf": 0.0325, "rr": 10.0
    }  # fmt: skip
    assert q["sources"] == [{"label": "S1", "id": 7}]
    assert q["ms"] == {"embed": 200, "rerank": 2901}
    assert set(q["methods"]) == {"keyword", "vector", "hybrid", "rerank"}
    assert data["chunks"]["7"]["text"] == "text"
    assert data["meta"]["threshold"] == 7


def test_separation_groups_answerable_and_unanswerable():
    groups = {d["id"]: d["group"] for d in build()["separation"]}
    assert groups == {"q001": "answerable", "q094": "unanswerable"}


def test_committed_replay_matches_committed_results():
    """site/data/replay.json must come from the newest committed eval results."""
    replay = json.loads(Path("site/data/replay.json").read_text())
    assert replay["meta"]["answer_run"].endswith(export_inspector.newest("answers-*.json").name)
    assert replay["meta"]["retrieval_run"].endswith(export_inspector.newest("run-*.json").name)
    assert len(replay["questions"]) == 105
    text = json.dumps(replay)
    # Key- and connection-string-shaped text only; runbook prose mentions "disk-pressure".
    assert not re.search(r"sk-[A-Za-z0-9_-]{20,}|npg_[A-Za-z0-9]{8,}|postgres(ql)?://", text)

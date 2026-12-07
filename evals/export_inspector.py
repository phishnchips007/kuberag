"""Build the Retrieval Inspector's replay data from committed eval results.

    uv run --env-file .env python -m evals.export_inspector

Reads the newest evals/results/run-*.json (retrieval lab) and answers-*.json
(grounded answers), fetches the text of every chunk they mention from the Neon
lab branch (read-only, free), and writes site/data/replay.json. The Inspector
is a static page that only replays this file: it never calls a model or a
database, so it can be hosted anywhere for free.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from evals import db
from evals.run import IN_SCOPE, NO_ANSWER, RESULTS
from kuberag.corpus import load_runbooks

OUT = Path(__file__).parent.parent / "site" / "data" / "replay.json"
METHODS = ("keyword", "vector", "hybrid", "rerank")


def newest(pattern: str) -> Path:
    files = sorted(RESULTS.glob(pattern))
    if not files:
        raise SystemExit(f"no {pattern} in {RESULTS}; run the evals first")
    return files[-1]


def r(value, digits: int = 4):
    return None if value is None else round(value, digits)


def slim_candidate(hit: dict) -> dict:
    return {
        "id": hit["chunk_id"],
        "vs": r(hit["vector_similarity"]),
        "vr": hit["vector_rank"],
        "ks": r(hit["keyword_score"]),
        "kr": hit["keyword_rank"],
        "rrf": r(hit["rrf_score"], 5),
        "rr": hit["rerank_score"],
    }


def question_entry(retrieval: dict, answer: dict) -> dict:
    trace, outcome = answer["trace"], answer["outcome"]
    methods = {}
    for method in METHODS:
        run = retrieval["runs"][f"section/{method}"]
        methods[method] = {
            "docs": run["docs"][:5],
            "mrr": run["metrics"].get("mrr@10"),
            "ms": round(run["ms"]),
        }
    checks = trace.get("checks") or {}
    return {
        "id": answer["id"],
        "split": answer["split"],
        "type": answer["type"],
        "question": answer["question"],
        "relevant": answer["relevant"],
        "expected": answer["expected"],
        "top_cosine": r(retrieval["runs"]["section/vector"]["top"][0]["vector_similarity"]),
        "methods": methods,
        "candidates": [slim_candidate(h) for h in trace["candidates"]],
        "sources": [{"label": s["id"], "id": s["chunk_id"]} for s in trace["sources"]],
        "status": trace["status"],
        "gate": trace["gate"],
        "top_rerank": trace["top_rerank_score"],
        "answer": trace["answer"],
        "clarifying_question": trace.get("clarifying_question", ""),
        "checks": {
            "invalid_citations": checks.get("invalid_citations", []),
            "ungrounded_commands": checks.get("ungrounded_commands", []),
            "unfamiliar_commands": outcome["unfamiliar_commands"],
            "downgraded": checks.get("downgraded", False),
            "notes": checks.get("notes", []),
        },
        "judge": None
        if answer["judge"] is None
        else [c for c in answer["judge"]["claims"] if not c["supported"]],
        "claims": outcome.get("claims"),
        "ms": {k: round(v) for k, v in trace["ms"].items()},
        "cost_usd": round(outcome["cost_usd"], 6),
    }


def build(retrieval_run: dict, answer_run: dict, chunks: dict[int, dict], titles: dict) -> dict:
    by_id = {rec["id"]: rec for rec in retrieval_run["records"]}
    questions = [question_entry(by_id[a["id"]], a) for a in answer_run["records"]]
    separation = [
        {
            "id": q["id"],
            "group": "answerable" if q["type"] in IN_SCOPE else "unanswerable",
            "cosine": q["top_cosine"],
            "rerank": q["top_rerank"],
        }
        for q in questions
        if q["type"] in IN_SCOPE | NO_ANSWER
    ]
    test = retrieval_run["summary"]
    return {
        "meta": {
            "retrieval_run": retrieval_run["meta"]["results_file"],
            "answer_run": answer_run["meta"]["results_file"],
            "threshold": answer_run["meta"]["threshold"],
            "answer_model": answer_run["meta"]["answer_model"],
            "embedding_model": retrieval_run["meta"]["embedding_model"],
            "rerank_model": retrieval_run["meta"]["rerank_model"],
        },
        "retrieval_summary": {
            m: {k: test[f"section/{m}"]["test"][k] for k in ("n", "recall@1", "recall@5", "mrr@10")}
            | {
                "p50_ms": test[f"section/{m}"]["latency_ms"]["p50"],
                "cost_per_1k": test[f"section/{m}"]["cost_usd_per_query"] * 1000,
            }
            for m in METHODS
        },
        "comparisons": retrieval_run["comparisons"],
        "answer_summary": answer_run["summary"]["test"],
        "separation": separation,
        "runbooks": titles,
        "chunks": {str(k): v for k, v in sorted(chunks.items())},
        "questions": questions,
    }


def fetch_chunks(ids: set[int]) -> dict[int, dict]:
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, doc_id, section, content FROM lab_chunks WHERE id = ANY(%s)",
            (sorted(ids),),
        )
        return {
            row[0]: {"doc": row[1], "section": row[2], "text": row[3]} for row in cur.fetchall()
        }


def main() -> int:
    retrieval_run = json.loads(newest("run-*.json").read_text())
    answer_run = json.loads(newest("answers-*.json").read_text())
    ids = {h["chunk_id"] for a in answer_run["records"] for h in a["trace"]["candidates"]}
    chunks = fetch_chunks(ids)
    missing = ids - set(chunks)
    if missing:
        raise SystemExit(f"{len(missing)} chunk ids not in lab_chunks; was the lab table rebuilt?")
    titles = {rb.doc_id: rb.title for rb in load_runbooks()}
    data = build(retrieval_run, answer_run, chunks, titles)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False))
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB, {len(data['questions'])} questions)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Score retrieval methods against evals/questions.jsonl on the Neon lab branch.

    uv run --env-file .env python -m evals.run                  # vector, keyword, hybrid
    uv run --env-file .env python -m evals.run --rerank section  # + LLM rerank (paid)

Writes evals/results/run-<timestamp>.json (every question, every ranking) and
evals/results/summary.md (tables generated from that JSON). Question embeddings
and rerank judgements are cached in evals/.cache, so a re-run costs nothing
unless the questions, corpus or prompt change.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from evals import db, openai_io
from evals.metrics import (
    mean,
    paired_bootstrap,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    to_doc_ranking,
)
from kuberag import rerank as reranker
from kuberag import search
from kuberag.corpus import CHUNKINGS
from kuberag.embeddings import to_pgvector

ROOT = Path(__file__).parent
QUESTIONS = ROOT / "questions.jsonl"
RESULTS = ROOT / "results"
RERANK_CACHE = ROOT / ".cache" / "rerank.jsonl"
IN_SCOPE = {"direct", "paraphrase", "keyword", "confusable"}
NO_ANSWER = {"out_of_scope", "adversarial"}
KS = (1, 3, 5, 10)


def load_questions() -> list[dict]:
    return [json.loads(line) for line in QUESTIONS.read_text().splitlines() if line.strip()]


class RerankCache:
    """Remembers judge scores per (prompt, model, question, candidate set)."""

    def __init__(self, path: Path = RERANK_CACHE):
        self.path = path
        self.entries = {}
        if path.exists():
            for line in path.read_text().splitlines():
                entry = json.loads(line)
                self.entries[entry["key"]] = entry

    @staticmethod
    def key(question: str, hits: list[search.Hit]) -> str:
        ids = ",".join(str(h.chunk_id) for h in hits[: reranker.RERANK_TOP])
        raw = f"{reranker.RERANK_MODEL}|{reranker.INSTRUCTIONS}|{question}|{ids}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def get_or_run(self, api, question: str, hits: list[search.Hit]) -> dict:
        key = self.key(question, hits)
        if key not in self.entries:
            result = reranker.rerank(api, question, hits)
            entry = {
                "key": key,
                "order": [h.chunk_id for h in result.hits[: reranker.RERANK_TOP]],
                "scores": {
                    str(h.chunk_id): h.rerank_score for h in result.hits[: reranker.RERANK_TOP]
                },
                "ms": result.ms,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            }
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as handle:
                handle.write(json.dumps(entry) + "\n")
            self.entries[key] = entry
        return self.entries[key]


def apply_cached_rerank(hits: list[search.Hit], entry: dict) -> list[search.Hit]:
    by_id = {h.chunk_id: h for h in hits}
    top = [by_id[i] for i in entry["order"]]
    for hit in top:
        hit.rerank_score = entry["scores"][str(hit.chunk_id)]
    return top + hits[reranker.RERANK_TOP :]


def score(ranking: list[str], relevant: set[str]) -> dict:
    if not relevant:
        return {}
    out = {f"recall@{k}": recall_at_k(ranking, relevant, k) for k in KS}
    out.update({f"precision@{k}": precision_at_k(ranking, relevant, k) for k in (3, 5)})
    out["mrr@10"] = reciprocal_rank(ranking, relevant, 10)
    return out


def hit_view(hit: search.Hit) -> dict:
    return {
        "chunk_id": hit.chunk_id,
        "doc_id": hit.doc_id,
        "section": hit.section,
        "vector_similarity": hit.vector_similarity,
        "vector_rank": hit.vector_rank,
        "keyword_score": hit.keyword_score,
        "keyword_rank": hit.keyword_rank,
        "rrf_score": hit.rrf_score,
        "rerank_score": hit.rerank_score,
    }


def evaluate(
    conn, api, questions: list[dict], chunkings: list[str], rerank_chunkings: set[str]
) -> list[dict]:
    embed_cache = openai_io.EmbeddingCache()
    rerank_cache = RerankCache()
    records = []
    for q in questions:
        emb = embed_cache.embed_one(api, q["question"])
        qvec = to_pgvector(emb["vector"])
        record = {k: q[k] for k in ("id", "split", "type", "question", "relevant")}
        record["embed_ms"], record["embed_tokens"], record["runs"] = emb["ms"], emb["tokens"], {}
        relevant = set(q["relevant"])
        for chunking in chunkings:
            timed = search.hybrid_search(conn, chunking, q["question"], qvec)
            vector_hits = sorted(
                (h for h in timed.hits if h.vector_rank), key=lambda h: h.vector_rank
            )
            keyword_hits = sorted(
                (h for h in timed.hits if h.keyword_rank), key=lambda h: h.keyword_rank
            )
            rankings = {"vector": vector_hits, "keyword": keyword_hits, "hybrid": timed.hits}
            ms = {
                "vector": emb["ms"] + timed.ms["vector_sql_ms"],
                "keyword": timed.ms["keyword_sql_ms"],
                "hybrid": emb["ms"] + sum(timed.ms.values()),
            }
            cost = {
                "vector": openai_io.cost_usd(openai_io.EMBED_MODEL, emb["tokens"]),
                "keyword": 0.0,
            }
            cost["hybrid"] = cost["vector"]
            if chunking in rerank_chunkings:
                entry = rerank_cache.get_or_run(api, q["question"], timed.hits)
                rankings["rerank"] = apply_cached_rerank(timed.hits, entry)
                ms["rerank"] = ms["hybrid"] + entry["ms"]
                cost["rerank"] = cost["hybrid"] + openai_io.cost_usd(
                    reranker.RERANK_MODEL, entry["input_tokens"], entry["output_tokens"]
                )
            for method, hits in rankings.items():
                docs = to_doc_ranking(h.doc_id for h in hits)
                record["runs"][f"{chunking}/{method}"] = {
                    "docs": docs[:10],
                    "metrics": score(docs, relevant),
                    "top": [hit_view(h) for h in hits[:5]],
                    "ms": ms[method],
                    "cost_usd": cost[method],
                }
        records.append(record)
        print(f"{q['id']} done", file=sys.stderr)
    return records


def aggregate(records: list[dict]) -> dict:
    configs = sorted({c for r in records for c in r["runs"]})
    summary = {}
    for config in configs:
        rows = [r for r in records if config in r["runs"]]
        entry = {}
        for split in ("dev", "test", "all"):
            chosen = [r for r in rows if split == "all" or r["split"] == split]
            in_scope = [r["runs"][config]["metrics"] for r in chosen if r["type"] in IN_SCOPE]
            entry[split] = {
                "n": len(in_scope),
                **({m: mean(x[m] for x in in_scope) for m in in_scope[0]} if in_scope else {}),
            }
            by_type = {}
            for qtype in ("keyword", "paraphrase", "direct", "confusable", "ambiguous"):
                subset = [r["runs"][config]["metrics"] for r in chosen if r["type"] == qtype]
                if subset:
                    by_type[qtype] = {
                        "n": len(subset),
                        "recall@5": mean(x["recall@5"] for x in subset),
                        "mrr@10": mean(x["mrr@10"] for x in subset),
                    }
            entry[split]["by_type"] = by_type
        latencies = [r["runs"][config]["ms"] for r in rows]
        entry["latency_ms"] = {"p50": percentile(latencies, 50), "p95": percentile(latencies, 95)}
        entry["cost_usd_per_query"] = mean(r["runs"][config]["cost_usd"] for r in rows)
        summary[config] = entry
    return summary


COMPARISONS = [
    ("section/hybrid", "section/vector"),
    ("section/hybrid", "section/keyword"),
    ("section/vector", "section/keyword"),
    ("section/hybrid", "paragraph/hybrid"),
    ("section/rerank", "section/hybrid"),
    ("section/rerank", "section/vector"),
]


def compare(records: list[dict], split: str = "test", metric: str = "mrr@10") -> list[dict]:
    """Paired bootstrap of the per-question metric difference between two configs."""
    rows = [r for r in records if r["split"] == split and r["type"] in IN_SCOPE]
    out = []
    for left, right in COMPARISONS:
        if not rows or left not in rows[0]["runs"] or right not in rows[0]["runs"]:
            continue
        a = [r["runs"][left]["metrics"][metric] for r in rows]
        b = [r["runs"][right]["metrics"][metric] for r in rows]
        diff, lo, hi = paired_bootstrap(a, b)
        out.append(
            {
                "left": left,
                "right": right,
                "metric": metric,
                "split": split,
                "n": len(rows),
                "mean_diff": diff,
                "ci95": [lo, hi],
                "left_better_on": sum(x > y for x, y in zip(a, b, strict=True)),
                "right_better_on": sum(y > x for x, y in zip(a, b, strict=True)),
                "significant": lo > 0 or hi < 0,
            }
        )
    return out


def score_separation(records: list[dict]) -> dict:
    """Top-1 vector similarity for answerable vs unanswerable questions.

    If the ranges overlap, a similarity cut-off cannot reliably decide
    'I don't know' - evidence that similarity is not a confidence score.
    """
    out = {}
    for config in sorted({c for r in records for c in r["runs"] if c.endswith("/vector")}):

        def top1(rows, config=config):
            return [
                r["runs"][config]["top"][0]["vector_similarity"]
                for r in rows
                if r["runs"][config]["top"]
            ]

        answerable = top1([r for r in records if r["type"] in IN_SCOPE])
        unanswerable = top1([r for r in records if r["type"] in NO_ANSWER])
        out[config] = {
            "answerable": {
                "min": min(answerable),
                "p10": percentile(answerable, 10),
                "median": percentile(answerable, 50),
            },
            "unanswerable": {"median": percentile(unanswerable, 50), "max": max(unanswerable)},
        }
    return out


def write_summary(
    path: Path, meta: dict, summary: dict, separation: dict, comparisons: list[dict]
) -> None:
    lines = [
        "# Retrieval lab results",
        "",
        f"Generated by `evals/run.py` at {meta['created']} from `{meta['results_file']}`. Do not edit by hand.",
        "",
        f"Corpus: {meta['runbooks']} runbooks. Questions: {meta['questions']}. Embeddings: `{openai_io.EMBED_MODEL}` "
        f"({openai_io.EMBED_DIMS} dims). Reranker: `{reranker.RERANK_MODEL}` judging the top {reranker.RERANK_TOP} hybrid candidates.",
        "Metrics are per runbook, over answerable questions (direct, paraphrase, keyword, confusable).",
        "",
        "## Test split (the reported numbers)",
        "",
        "| Chunking / method | n | Recall@1 | Recall@3 | Recall@5 | Precision@3 | MRR@10 | p50 ms | p95 ms | $ per 1k queries |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for config, entry in summary.items():
        t = entry["test"]
        lines.append(
            f"| {config} | {t['n']} | {t['recall@1']:.3f} | {t['recall@3']:.3f} | {t['recall@5']:.3f} | "
            f"{t['precision@3']:.3f} | {t['mrr@10']:.3f} | {entry['latency_ms']['p50']:.0f} | "
            f"{entry['latency_ms']['p95']:.0f} | {entry['cost_usd_per_query'] * 1000:.4f} |"
        )
    lines += ["", "## By question type (test split, Recall@5 / MRR@10)", ""]
    types = ("keyword", "paraphrase", "direct", "confusable", "ambiguous")
    lines += ["| Chunking / method | " + " | ".join(types) + " |", "|---" * (len(types) + 1) + "|"]
    for config, entry in summary.items():
        cells = []
        for qtype in types:
            stat = entry["test"]["by_type"].get(qtype)
            cells.append(
                f"{stat['recall@5']:.2f} / {stat['mrr@10']:.2f} (n={stat['n']})" if stat else "-"
            )
        lines.append(f"| {config} | " + " | ".join(cells) + " |")
    lines += ["", "## Dev split (used for tuning)", ""]
    lines += ["| Chunking / method | n | Recall@5 | MRR@10 |", "|---|---|---|---|"]
    for config, entry in summary.items():
        d = entry["dev"]
        lines.append(f"| {config} | {d['n']} | {d['recall@5']:.3f} | {d['mrr@10']:.3f} |")
    lines += [
        "",
        "## Can a similarity cut-off detect unanswerable questions?",
        "",
        "Top-1 cosine similarity (all splits). Overlapping ranges mean a threshold alone cannot separate them.",
        "",
        "| Chunking | answerable min | answerable p10 | answerable median | unanswerable median | unanswerable max |",
        "|---|---|---|---|---|---|",
    ]
    for config, s in separation.items():
        a, u = s["answerable"], s["unanswerable"]
        lines.append(
            f"| {config.split('/')[0]} | {a['min']:.3f} | {a['p10']:.3f} | {a['median']:.3f} | {u['median']:.3f} | {u['max']:.3f} |"
        )
    lines += [
        "",
        "## Is the difference real? (test split, MRR@10, paired bootstrap)",
        "",
        "Mean per-question difference with a 95% confidence interval from 10,000 resamples of the questions. "
        "If the interval contains 0, the gap could be luck of which questions were asked.",
        "",
        "| Comparison | n | Mean difference | 95% CI | Questions better / worse | Verdict |",
        "|---|---|---|---|---|---|",
        *[
            f"| {c['left']} vs {c['right']} | {c['n']} | {c['mean_diff']:+.3f} | "
            f"[{c['ci95'][0]:+.3f}, {c['ci95'][1]:+.3f}] | {c['left_better_on']} / {c['right_better_on']} | "
            f"{'real difference' if c['significant'] else 'not distinguishable'} |"
            for c in comparisons
        ],
        "",
        "## How to read this",
        "",
        "- Latency is measured from the developer laptop to OpenAI and to Neon (us-east-1), so network round trips dominate. It includes the question's embedding call for every method except keyword.",
        "- Cost uses the per-token prices in `evals/openai_io.py` and the token counts the API reported.",
        "- Recall@K: share of the relevant runbooks in the top K. MRR@10: 1/rank of the first relevant runbook. Precision@3 is capped by how many runbooks are relevant (usually 1, so the maximum is about 0.33).",
    ]
    path.write_text("\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--chunking", default=",".join(CHUNKINGS))
    parser.add_argument("--rerank", default="", help="comma-separated chunkings to rerank (paid)")
    args = parser.parse_args(argv)
    chunkings = [c for c in args.chunking.split(",") if c]
    rerank_chunkings = {c for c in args.rerank.split(",") if c}

    questions = load_questions()
    api = openai_io.client()
    started = time.perf_counter()
    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(DISTINCT doc_id) FROM lab_chunks")
            runbooks = cur.fetchone()[0]
        records = evaluate(conn, api, questions, chunkings, rerank_chunkings)

    created = datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%SZ")
    RESULTS.mkdir(exist_ok=True)
    results_file = RESULTS / f"run-{created}.json"
    summary = aggregate(records)
    separation = score_separation(records)
    comparisons = compare(records)
    meta = {
        "created": created,
        "results_file": f"evals/results/{results_file.name}",
        "runbooks": runbooks,
        "questions": len(questions),
        "embedding_model": openai_io.EMBED_MODEL,
        "rerank_model": reranker.RERANK_MODEL if rerank_chunkings else None,
        "prices_per_million_tokens": openai_io.PRICES,
        "wall_seconds": round(time.perf_counter() - started, 1),
    }
    results_file.write_text(
        json.dumps(
            {
                "meta": meta,
                "summary": summary,
                "separation": separation,
                "comparisons": comparisons,
                "records": records,
            },
            indent=1,
        )
    )
    write_summary(RESULTS / "summary.md", meta, summary, separation, comparisons)
    print(f"wrote {results_file} and {RESULTS / 'summary.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

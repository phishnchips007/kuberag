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
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from evals import db, openai_io
from evals.cache import JsonlCache, cache_key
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
from kuberag.search import hit_dict

ROOT = Path(__file__).parent
QUESTIONS = ROOT / "questions.jsonl"
RESULTS = ROOT / "results"
RERANK_CACHE = ROOT / ".cache" / "rerank.jsonl"
IN_SCOPE = {"direct", "paraphrase", "keyword", "confusable"}
NO_ANSWER = {"out_of_scope", "adversarial"}
KS = (1, 3, 5, 10)
QTYPES = ("keyword", "paraphrase", "direct", "confusable", "ambiguous")


def load_questions() -> list[dict]:
    return [json.loads(line) for line in QUESTIONS.read_text().splitlines() if line.strip()]


class RerankCache(JsonlCache):
    """Remembers judge scores per (prompt, model, question, candidate set)."""

    def __init__(self, path: Path = RERANK_CACHE):
        super().__init__(path)

    @staticmethod
    def key(question: str, hits: list[search.Hit]) -> str:
        ids = ",".join(str(h.chunk_id) for h in hits[: reranker.RERANK_TOP])
        return cache_key(reranker.RERANK_MODEL, reranker.INSTRUCTIONS, question, ids)

    def get_or_run(self, api, question: str, hits: list[search.Hit]) -> dict:
        key = self.key(question, hits)
        if key not in self:
            result = reranker.rerank(api, question, hits)
            top = result.hits[: reranker.RERANK_TOP]
            self.put(
                {
                    "key": key,
                    "order": [h.chunk_id for h in top],
                    "scores": {str(h.chunk_id): h.rerank_score for h in top},
                    "ms": result.ms,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                }
            )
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
                    "top": [hit_dict(h) for h in hits[:5]],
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
            for qtype in QTYPES:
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
    if not rows:
        return []
    out = []
    for left, right in COMPARISONS:
        if left not in rows[0]["runs"] or right not in rows[0]["runs"]:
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


def top1_similarity(records: list[dict], config: str, types: set[str]) -> list[float]:
    return [
        r["runs"][config]["top"][0]["vector_similarity"]
        for r in records
        if r["type"] in types and r["runs"][config]["top"]
    ]


def score_separation(records: list[dict]) -> dict:
    """Top-1 vector similarity for answerable vs unanswerable questions.

    If the ranges overlap, a similarity cut-off cannot reliably decide
    'I don't know' - evidence that similarity is not a confidence score.
    """
    out = {}
    for config in sorted({c for r in records for c in r["runs"] if c.endswith("/vector")}):
        answerable = top1_similarity(records, config, IN_SCOPE)
        unanswerable = top1_similarity(records, config, NO_ANSWER)
        out[config] = {
            "answerable": {
                "min": min(answerable),
                "p10": percentile(answerable, 10),
                "median": percentile(answerable, 50),
            },
            "unanswerable": {"median": percentile(unanswerable, 50), "max": max(unanswerable)},
        }
    return out


def md_row(cells: list) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def md_table(header: list[str], rows: list[list]) -> list[str]:
    """Markdown table lines: header, separator, one line per row."""
    return [md_row(header), "|---" * len(header) + "|", *(md_row(r) for r in rows)]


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
    ]
    metrics = ("recall@1", "recall@3", "recall@5", "precision@3", "mrr@10")
    lines += md_table(
        ["Chunking / method", "n", "Recall@1", "Recall@3", "Recall@5", "Precision@3", "MRR@10"]
        + ["p50 ms", "p95 ms", "$ per 1k queries"],
        [
            [config, e["test"]["n"]]
            + [f"{e['test'][m]:.3f}" for m in metrics]
            + [
                f"{e['latency_ms']['p50']:.0f}",
                f"{e['latency_ms']['p95']:.0f}",
                f"{e['cost_usd_per_query'] * 1000:.4f}",
            ]
            for config, e in summary.items()
        ],
    )

    def by_type(stat):
        return f"{stat['recall@5']:.2f} / {stat['mrr@10']:.2f} (n={stat['n']})" if stat else "-"

    lines += ["", "## By question type (test split, Recall@5 / MRR@10)", ""]
    lines += md_table(
        ["Chunking / method", *QTYPES],
        [
            [config] + [by_type(e["test"]["by_type"].get(t)) for t in QTYPES]
            for config, e in summary.items()
        ],
    )
    lines += ["", "## Dev split (used for tuning)", ""]
    lines += md_table(
        ["Chunking / method", "n", "Recall@5", "MRR@10"],
        [
            [c, e["dev"]["n"], f"{e['dev']['recall@5']:.3f}", f"{e['dev']['mrr@10']:.3f}"]
            for c, e in summary.items()
        ],
    )
    lines += [
        "",
        "## Can a similarity cut-off detect unanswerable questions?",
        "",
        "Top-1 cosine similarity (all splits). Overlapping ranges mean a threshold alone cannot separate them.",
        "",
    ]
    lines += md_table(
        ["Chunking", "answerable min", "answerable p10", "answerable median", "unanswerable median", "unanswerable max"],
        [
            [config.split("/")[0]]
            + [f"{v:.3f}" for v in (s["answerable"]["min"], s["answerable"]["p10"], s["answerable"]["median"], s["unanswerable"]["median"], s["unanswerable"]["max"])]
            for config, s in separation.items()
        ],
    )  # fmt: skip
    lines += [
        "",
        "## Is the difference real? (test split, MRR@10, paired bootstrap)",
        "",
        "Mean per-question difference with a 95% confidence interval from 10,000 resamples of the questions. "
        "If the interval contains 0, the gap could be luck of which questions were asked.",
        "",
    ]
    lines += md_table(
        ["Comparison", "n", "Mean difference", "95% CI", "Questions better / worse", "Verdict"],
        [
            [
                f"{c['left']} vs {c['right']}",
                c["n"],
                f"{c['mean_diff']:+.3f}",
                f"[{c['ci95'][0]:+.3f}, {c['ci95'][1]:+.3f}]",
                f"{c['left_better_on']} / {c['right_better_on']}",
                "real difference" if c["significant"] else "not distinguishable",
            ]
            for c in comparisons
        ],
    )
    lines += [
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

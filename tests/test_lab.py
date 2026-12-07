"""Retrieval-lab logic with no database and no paid calls."""

import json
from types import SimpleNamespace

import pytest

from evals import db, metrics
from evals.run import aggregate, apply_cached_rerank, score
from kuberag import rerank, search
from kuberag.corpus import chunk_runbook, load_runbooks, parse_runbook


def hit(chunk_id, doc_id, **kw):
    return search.Hit(chunk_id, doc_id, 0, "Section", f"text {chunk_id}", **kw)


# --- corpus -----------------------------------------------------------------


def test_parse_runbook_strips_front_matter():
    rb = parse_runbook(
        next(iter(sorted(__import__("pathlib").Path("data/runbooks").glob("oomkilled.md"))))
    )
    assert rb.doc_id == "oomkilled"
    assert rb.title.startswith("OOMKilled")
    assert not rb.body.startswith("---")
    assert "sources:" not in rb.body


def test_section_chunks_carry_heading_and_title():
    rb = next(r for r in load_runbooks() if r.doc_id == "crashloop")
    chunks = chunk_runbook(rb, "section")
    sections = [c.section for c in chunks]
    assert "Symptoms" in sections and "Investigation" in sections
    assert all(len(c.content) <= 1500 for c in chunks)
    assert chunks[0].embedding_text().startswith(rb.title)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_keywords_list_is_not_indexed():
    """The front-matter keywords overlap the eval questions; indexing them would leak answers."""
    for rb in load_runbooks():
        for chunking in ("paragraph", "section"):
            for c in chunk_runbook(rb, chunking):
                assert "keywords:" not in c.content


def test_unknown_chunking_rejected():
    with pytest.raises(ValueError):
        chunk_runbook(load_runbooks()[0], "sentences")


# --- fusion -----------------------------------------------------------------


def test_rrf_rewards_agreement_between_lists():
    vector = [hit(1, "a", vector_rank=1), hit(2, "b", vector_rank=2), hit(3, "c", vector_rank=3)]
    keyword = [hit(3, "c", keyword_rank=1), hit(4, "d", keyword_rank=2)]
    fused = search.rrf_fuse(vector, keyword)
    assert [h.chunk_id for h in fused] == [3, 1, 2, 4]
    top = fused[0]
    assert top.vector_rank == 3 and top.keyword_rank == 1
    assert top.rrf_score == pytest.approx(1 / 63 + 1 / 61)


def test_rrf_does_not_mutate_inputs():
    vector = [hit(1, "a", vector_rank=1)]
    search.rrf_fuse(vector, [hit(1, "a", keyword_rank=1)])
    assert vector[0].rrf_score is None and vector[0].keyword_rank is None


# --- metrics ----------------------------------------------------------------


def test_doc_ranking_keeps_best_chunk_position():
    assert metrics.to_doc_ranking(["a", "b", "a", "c", "b"]) == ["a", "b", "c"]


def test_recall_precision_mrr():
    ranking = ["x", "a", "y", "b"]
    assert metrics.recall_at_k(ranking, {"a", "b"}, 1) == 0
    assert metrics.recall_at_k(ranking, {"a", "b"}, 2) == 0.5
    assert metrics.recall_at_k(ranking, {"a", "b"}, 4) == 1
    assert metrics.precision_at_k(ranking, {"a"}, 3) == pytest.approx(1 / 3)
    assert metrics.reciprocal_rank(ranking, {"a", "b"}) == 0.5
    assert metrics.reciprocal_rank(ranking, {"z"}) == 0.0


def test_recall_undefined_without_labels():
    with pytest.raises(ValueError):
        metrics.recall_at_k(["a"], set(), 1)


def test_percentile_nearest_rank():
    assert metrics.percentile([5, 1, 3, 2, 4], 50) == 3
    assert metrics.percentile(range(1, 101), 95) == 95


def test_score_skips_unanswerable_questions():
    assert score(["a"], set()) == {}
    assert score(["a", "b"], {"b"})["mrr@10"] == 0.5


# --- rerank -----------------------------------------------------------------


def test_rerank_input_fences_untrusted_text():
    text = rerank.build_input("why?", [hit(1, "a")])
    assert "<question>" in text and '<candidate id="0"' in text and "</candidate>" in text


def test_apply_scores_sorts_and_keeps_order_for_ties():
    candidates = [hit(1, "a"), hit(2, "b"), hit(3, "c")]
    ordered = rerank.apply_scores(candidates, [{"id": 0, "score": 3}, {"id": 1, "score": 9}])
    assert [h.chunk_id for h in ordered] == [2, 1, 3]
    assert ordered[-1].rerank_score == -1  # missing score sinks to the bottom


def test_rerank_calls_model_with_strict_schema():
    seen = {}

    def create(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(
            output_text=json.dumps({"scores": [{"id": 0, "score": 1}, {"id": 1, "score": 8}]}),
            usage=SimpleNamespace(input_tokens=100, output_tokens=10),
        )

    api = SimpleNamespace(responses=SimpleNamespace(create=create))
    result = rerank.rerank(api, "q", [hit(1, "a"), hit(2, "b"), hit(3, "c")], top=2)
    assert [h.chunk_id for h in result.hits] == [2, 1, 3]
    assert seen["text"]["format"]["strict"] is True
    assert seen["temperature"] == 0
    assert result.input_tokens == 100


def test_cached_rerank_replays_order():
    hits = [hit(1, "a"), hit(2, "b")]
    replay = apply_cached_rerank(hits, {"order": [2, 1], "scores": {"2": 9, "1": 2}})
    assert [h.chunk_id for h in replay] == [2, 1]
    assert replay[0].rerank_score == 9


# --- safety and aggregation ---------------------------------------------------


def test_lab_guard_refuses_production_endpoint(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@ep-prod.neon.tech/db")
    monkeypatch.setenv("LAB_DATABASE_URL", "postgresql://u:p@ep-prod.neon.tech/db?x=1")
    with pytest.raises(RuntimeError, match="same Neon endpoint"):
        db.lab_database_url()
    monkeypatch.setenv("LAB_DATABASE_URL", "postgresql://u:p@ep-lab.neon.tech/db")
    assert "ep-lab" in db.lab_database_url()


def test_lab_guard_requires_url(monkeypatch):
    monkeypatch.delenv("LAB_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="LAB_DATABASE_URL"):
        db.lab_database_url()


def test_aggregate_only_averages_answerable_questions():
    def record(split, qtype, mrr):
        metrics_ = {
            "recall@1": mrr,
            "recall@3": 1,
            "recall@5": 1,
            "recall@10": 1,
            "precision@3": 0.3,
            "precision@5": 0.2,
            "mrr@10": mrr,
        }
        return {
            "split": split,
            "type": qtype,
            "runs": {
                "section/vector": {
                    "metrics": metrics_ if qtype != "out_of_scope" else {},
                    "ms": 100,
                    "cost_usd": 0.0,
                }
            },
        }

    summary = aggregate(
        [
            record("test", "keyword", 1.0),
            record("test", "paraphrase", 0.5),
            record("test", "out_of_scope", 0),
        ]
    )
    test = summary["section/vector"]["test"]
    assert test["n"] == 2
    assert test["mrr@10"] == 0.75
    assert test["by_type"]["keyword"]["mrr@10"] == 1.0


def test_paired_bootstrap_detects_clear_and_unclear_gaps():
    better = [1.0] * 40 + [0.5] * 10
    worse = [0.5] * 40 + [0.5] * 10
    diff, lo, hi = metrics.paired_bootstrap(better, worse)
    assert diff == pytest.approx(0.4) and lo > 0
    noisy_a = [1.0, 0.0] * 25
    noisy_b = [0.0, 1.0] * 25
    _, lo, hi = metrics.paired_bootstrap(noisy_a, noisy_b)
    assert lo < 0 < hi

"""Retrieval metrics, computed per runbook (document), not per chunk.

A ranked chunk list is first collapsed to a ranked list of runbooks: each
runbook appears once, at the position of its best chunk. Labels in
questions.jsonl are runbook ids, so this keeps the scores independent of how
the runbooks were chunked.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence


def to_doc_ranking(doc_ids: Iterable[str]) -> list[str]:
    seen: list[str] = []
    for doc_id in doc_ids:
        if doc_id not in seen:
            seen.append(doc_id)
    return seen


def recall_at_k(ranking: Sequence[str], relevant: set[str], k: int) -> float:
    """Share of the relevant runbooks found in the top k. 'Did we find it at all?'"""
    if not relevant:
        raise ValueError("recall is undefined without relevant documents")
    return len(set(ranking[:k]) & relevant) / len(relevant)


def precision_at_k(ranking: Sequence[str], relevant: set[str], k: int) -> float:
    """Share of the top k that is relevant. Divides by k even when fewer results came back."""
    return len(set(ranking[:k]) & relevant) / k


def reciprocal_rank(ranking: Sequence[str], relevant: set[str], k: int = 10) -> float:
    """1 / rank of the first relevant runbook within the top k, else 0. Averaged, this is MRR."""
    for position, doc_id in enumerate(ranking[:k], start=1):
        if doc_id in relevant:
            return 1.0 / position
    return 0.0


def mean(values: Iterable[float]) -> float:
    values = list(values)
    return sum(values) / len(values) if values else float("nan")


def percentile(values: Iterable[float], pct: float) -> float:
    """Nearest-rank percentile (pct in 0-100)."""
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    index = max(0, min(len(ordered) - 1, math.ceil(pct / 100 * len(ordered)) - 1))
    return ordered[index]


def paired_bootstrap(a: list[float], b: list[float], resamples: int = 10_000, seed: int = 0):
    """Mean of (a - b) per question, with a 95% bootstrap confidence interval.

    Both methods are scored on the same questions, so we resample *questions*
    (with replacement) and recompute the mean difference each time. If the
    middle 95% of those differences excludes 0, the gap is unlikely to be luck
    from which questions happened to be in the set.
    """
    import random

    if len(a) != len(b) or not a:
        raise ValueError("need two equal-length, non-empty score lists")
    diffs = [x - y for x, y in zip(a, b, strict=True)]
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    return sum(diffs) / n, means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]

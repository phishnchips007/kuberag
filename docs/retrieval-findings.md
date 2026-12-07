# Retrieval lab: findings

Run `run-2026-12-07T02-06-16Z` (`evals/results/`). Every number below is copied from the generated [`evals/results/summary.md`](../evals/results/summary.md), or computed from the run JSON as described. Setup: 33 runbooks, 105 questions, `text-embedding-3-small`, Neon `lab` branch, exact (non-HNSW) vector search. Headline numbers are on the **test split**: 57 answerable questions, never used for tuning.

## Results (test split)

| Method (section chunks) | Recall@1 | Recall@5 | MRR@10 | p50 latency | Cost per 1k queries |
|---|---|---|---|---|---|
| Keyword (Postgres full-text) | 0.658 | 0.921 | 0.792 | 21 ms | $0.0000 |
| Vector (pgvector cosine) | 0.807 | 0.974 | 0.907 | 226 ms | $0.0003 |
| Hybrid (RRF of both) | 0.877 | 0.982 | 0.944 | 248 ms | $0.0003 |
| Hybrid + LLM rerank (top 20) | **0.939** | **1.000** | **0.991** | 2,971 ms | $1.67 |

## What the lab showed

1. **Hybrid beats either retriever alone, and the gap is real.** Hybrid vs. vector: +0.037 MRR, 95% CI [+0.006, +0.075]; better on 7 questions, worse on 1. Hybrid vs. keyword: +0.153 MRR. Keyword search alone is weak on plain-language questions (paraphrase MRR 0.65 vs. 0.87 for hybrid), and fusion keeps vector search's strength there.
2. **Reranking is the biggest quality step, and the most expensive one.** Rerank vs. hybrid: +0.047 MRR, CI [+0.012, +0.094]; better on 5 questions, worse on 0. The right runbook is ranked first 94% of the time instead of 88%. It costs about 12× the latency (an extra LLM call of about 2.7 s) and about $1.67 per 1,000 questions, against about $0.0003 for embeddings.
3. **Section-level chunks vs. 3,500-character paragraph chunks: no measurable difference.** Section hybrid vs. paragraph hybrid: +0.045, CI [−0.020, +0.111], so the interval includes 0. Section chunks are still the better choice for the product, because they give the generator smaller, more focused evidence and the Inspector readable citations ("OOMKilled → Investigation"). But I can't claim they retrieve better.
4. **Similarity is not confidence. A cosine cut-off can't detect unanswerable questions.** With section chunks, the worst answerable question's top similarity was 0.358, while one unanswerable question reached 0.489. The ranges overlap, so no threshold separates them. The deployed MVP's cut-off of 0.20 is below every score observed, so in practice it never abstains.
5. **The reranker's score does separate them on this set.** Computed from the run JSON: every answerable question's top rerank score was 9 or 10 (87 questions, all splits); every out-of-scope or adversarial question's top score was 5 or lower (12 questions; the highest were EKS upgrades and Kafka lag, at 5). That makes "abstain unless the best evidence scores ≥ 7" a promising rule for Phase 4. It's an observation on 12 negatives, not a guarantee, and the threshold must be chosen on the dev split.
6. **Keyword search is fast and free.** It runs in about 21 ms at $0. Vector search's 226 ms is almost all the OpenAI embedding round trip (measured from a laptop); the database part is a few milliseconds.

## Caveats (read before quoting the numbers)

- **The test is probably easier than real use.** The runbooks and the questions were written in the same project, by the same author, so questions may echo the runbooks' wording, and Recall@5 is near the ceiling (0.92–1.00) for every method. Questions from other people, or real incident tickets, would likely score lower and separate the methods more. Next step: a held-out set written by someone else.
- **Small sample.** 57 test questions. Differences of a few hundredths are within noise unless the bootstrap interval says otherwise. On the dev split, vector (0.961) edged hybrid (0.922) on MRR, which shows how much 30 questions can wobble.
- **Latency is from a developer laptop** to OpenAI and to Neon in us-east-1, so it includes internet round trips. In-region (Lambda) numbers would be lower, especially for the database calls.
- **The reranker is a model.** Scores can shift with model updates. Judgements are cached so this run can be reproduced, and the prompt version is part of the cache key.
- **Costs** use OpenAI list prices read on 2026-12-06 (`evals/openai_io.py`) and the token counts the API reported. This full run spent $0.175 on reranking and $0.0016 on embeddings.

## Decision for the product

Use **section chunks + hybrid retrieval** as the default first stage, and **LLM rerank** as the second stage when answering questions. Use the rerank score (not cosine similarity) as the evidence-strength signal for abstention in Phase 4. Keep keyword-only and vector-only modes visible in the Retrieval Inspector, so the differences above can be demonstrated live.

## Reproduce

```bash
uv run --env-file .env python -m evals.load              # rebuild the lab table (cached embeddings: ~$0)
uv run --env-file .env python -m evals.run --rerank section
```
With the caches in `evals/.cache/` present, a re-run makes no paid calls. Without them, a full run costs about $0.18.

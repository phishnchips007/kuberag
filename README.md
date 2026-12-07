# KubeRAG

[![ci](https://github.com/phishnchips007/kuberag/actions/workflows/ci.yml/badge.svg)](https://github.com/phishnchips007/kuberag/actions/workflows/ci.yml)

**Measured RAG for Kubernetes troubleshooting.** Answers come from a library of 33 research-backed runbooks. Each answer cites its sources, refuses when the evidence is weak, and is scored against 105 labelled questions. The point of the project is to **measure** retrieval and grounding, not just to demo a chatbot.

**[Open the Retrieval Inspector →](https://phishnchips007.github.io/kuberag/)** It replays every recorded question, with every score, source and check. Nothing on it calls a model.

![The Retrieval Inspector showing one question: the answer with cited sources, the evidence-gate score, and checks that flag a command the runbooks never mention](docs/images/inspector-question.png)

**Highlights (held-out test split):**
- Hybrid search plus LLM reranking raised MRR@10 from **0.907** (vector only) to **0.991**. Each step's gain holds up in a paired bootstrap.
- Cosine similarity **can't** tell answerable questions from unanswerable ones, but the reranker's score can. Answers are gated on it, and **all 8** out-of-scope and adversarial test questions were refused before the answer model ran.
- Citations and `kubectl` commands are checked in code. An LLM judge found **99%** of claims supported, and the checks caught the one answer that invented a broader command than the runbook advises.

![Two charts: top cosine similarity overlaps between answerable and unanswerable questions, while top rerank scores separate them around the threshold of 7](docs/images/inspector-similarity.png)

> **Status: all six phases done (December 2026).** The Inspector is live on GitHub Pages; the AWS ingestion pipeline below is live, with 30-day log retention and a failure queue added.

## Retrieval results (test split, 57 answerable questions)

| Method | Recall@1 | MRR@10 | p50 latency | Cost / 1k queries |
|---|---|---|---|---|
| Keyword (Postgres full-text) | 0.658 | 0.792 | 21 ms | $0.0000 |
| Vector (pgvector cosine) | 0.807 | 0.907 | 226 ms | $0.0003 |
| Hybrid (reciprocal rank fusion) | 0.877 | 0.944 | 248 ms | $0.0003 |
| Hybrid + LLM rerank | 0.939 | 0.991 | 2,971 ms | $1.67 |

Hybrid beats vector, and rerank beats hybrid; both gaps hold up in a paired bootstrap. Cosine similarity could **not** tell answerable from unanswerable questions; the reranker's score could. Read [docs/retrieval-findings.md](docs/retrieval-findings.md) for the analysis and caveats, and [evals/results/summary.md](evals/results/summary.md) for the generated tables. Every number comes from `evals/run.py`.

Grounded answers (test split): every out-of-scope and adversarial question was refused at the evidence gate, before the answer model ran; every answer cited a relevant runbook; a judge model found 99% of claims supported. The weak spot is commands: 79% appear verbatim in the sources, and one answer invented a broader command than the runbook advises. See [docs/answer-findings.md](docs/answer-findings.md) and [evals/results/answers-summary.md](evals/results/answers-summary.md).

## Retrieval Inspector

A static page in [`site/`](site/) that replays the recorded runs: for any of the 105 questions it shows the answer or refusal, the evidence-gate score against the threshold, every check, the passages given to the model, the four retrievers side by side, and a ledger of all 20 candidates with every score. The overview charts why cosine similarity can't decide refusals and the rerank score can. Nothing on the page calls a model or a database. See [docs/inspector.md](docs/inspector.md).

```bash
python3 -m http.server 8765 --directory site
```
Then open http://localhost:8765.

## How it works today

```
 runbook .md ──upload──▶ S3  kuberag-runbooks-01/runbooks/
                            │  "object created" event (prefix runbooks/, suffix .md)
                            ▼
                ┌─ Lambda kuberag-ingestion (Python 3.13, 512 MB, 30 s) ─┐
  ingest:       │ read file → chunk → embed (OpenAI, 1536 numbers each) │
                │ → replace that file's rows in Postgres                │
  question:     │ embed question → 4 nearest chunks by cosine distance  │
  (aws lambda   │ → drop weak matches → gpt-4.1-mini answers from those │
   invoke)      │   chunks only, citing [file#chunk]                    │
                └───────────────────────────┬────────────────────────────┘
                                            ▼
                        Neon Postgres + pgvector  (table runbook_chunks)
```

| Piece | Detail |
|---|---|
| Embeddings | `text-embedding-3-small`, 1536 dimensions |
| Chunking | whole paragraphs packed up to 3,500 characters, 350-character overlap between chunks. The new runbooks split into 2–3 chunks each. |
| Search | pgvector `<=>` (cosine distance); similarity = 1 − distance, top 4, matches below 0.20 dropped |
| Answering | OpenAI Responses API, `gpt-4.1-mini`, told to use only the given chunks and to say when it can't answer |
| Secrets | OpenAI key and Neon URL in AWS Secrets Manager; the Lambda only knows the secret names |
| Permissions | Lambda role may read `runbooks/*` in the one bucket and those two secrets, and write its own logs. Nothing else. |

A similarity score says how close two pieces of text are in meaning. It is a ranking signal, not the probability an answer is right.

## Code layout

| Path | What it does |
|---|---|
| `kuberag/handler.py` | Lambda entry point: S3 event → ingest, JSON question → answer |
| `kuberag/ingest.py` | S3 object → chunks → embeddings → Postgres |
| `kuberag/chunking.py` | paragraph-packing chunker with overlap |
| `kuberag/embeddings.py` | OpenAI embedding call and pgvector formatting |
| `kuberag/store.py` | all SQL; works with both table layouts (see below) |
| `kuberag/retrieval.py` | question → nearest chunks |
| `kuberag/generation.py` | answer prompt used by the deployed Lambda (legacy) |
| `kuberag/answer.py` | grounded answers: evidence gate, cited sources, citation and command checks, trace |
| `kuberag/credentials.py` | env var locally, Secrets Manager in AWS |
| `lambda_function.py` | keeps the deployed handler name `lambda_function.lambda_handler` working |
| `sql/schema.sql` | the intended ("enhanced") table: adds S3 ETag, chunk index, metadata, HNSW index. **Not applied yet.** |
| `data/runbooks/` | 33 runbooks written from the official Kubernetes docs (see [docs/corpus.md](docs/corpus.md)) |
| `evals/questions.jsonl` | 105 labelled questions with dev/test splits (see [evals/README.md](evals/README.md)) |

The live S3 bucket and Neon table still hold only the original 3 short runbooks; the expanded corpus hasn't been uploaded (uploading triggers paid embedding and changes the live table). The live Neon table also still uses the first, simpler layout (`filename, content, embedding`). Until it is migrated, a re-uploaded file is always re-embedded; it never creates duplicates.

## Run the tests

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Tests use fakes for S3, Postgres and OpenAI, so they are free and need no credentials.

## What has been verified (December 2026 audit)

- Verified: the S3 bucket, trigger, Lambda, IAM role and both secrets exist as described above. The deployed code matches the October build exactly. Neon holds 3 rows of 1536-dimension vectors. No credentials were found in code, the deployment package or the CloudWatch logs.
- Not re-verified: a live question → answer run. It costs an OpenAI call and is waiting for approval.
- December 2026: the original OpenAI key had expired. The secret `kuberag/openai-api-key` now holds a working key, checked with a free model lookup. An end-to-end ingestion run has not been re-tested.
- Hardening verified after applying: logs are kept 30 days; failed async invocations (after 2 retries or 1 hour) go to the encrypted SQS queue `kuberag-ingestion-failures`; the role may send only to that queue.

## Roadmap

1. **Recover:** this repo, modules, tests. *(done)*
2. **Corpus and question set:** 33 runbooks, 105 labelled questions, including out-of-scope, ambiguous and adversarial ones. *(done)*
3. **Retrieval lab:** vector vs. hybrid (Postgres full-text + vector, reciprocal rank fusion) vs. reranking. Recall@K, Precision@K, MRR, latency and cost per query. *(done)*
4. **Grounded generation:** checked citations, abstention, retrieved text treated as untrusted *(done)*
5. **Retrieval Inspector UI:** static replay site *(done)*
6. **Publish and harden:** CI and Pages workflows; `scripts/harden_aws.sh` added 30-day log retention, an encrypted failure queue and a send-only IAM policy for ingestion *(done)*

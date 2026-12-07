# Engineering notes

Details for engineers reviewing the code. The [README](../README.md) is the overview.

## Live system vs. evaluated pipeline

- **Ingestion (live on AWS):** S3 bucket `kuberag-runbooks-01/runbooks/` → Lambda `kuberag-ingestion` (Python 3.13, 512 MB, 30 s) → Neon Postgres + pgvector.
  - An upload fires an S3 event that invokes the Lambda asynchronously.
  - Failed invocations are retried twice. Events older than one hour, or still failing, go to the encrypted SQS queue `kuberag-ingestion-failures`.
  - Logs are kept for 30 days.
  - The role can read only that bucket prefix and the two secrets, write its own logs, and send to that queue.
- **What the live Lambda runs:** the original pipeline, which answers from the 4 nearest chunks by cosine distance with a 0.20 cut-off. The live table (`runbook_chunks`) still holds only the 3 original runbooks, in the original layout.
- **What was evaluated:** hybrid search, LLM rerank, the evidence gate and the grounded answers, run against the full 33-runbook corpus on a separate Neon branch (`lab_chunks`).
  - Moving the live Lambda to this pipeline means applying `sql/schema.sql` to production, uploading the corpus (a paid embedding run), and redeploying with `scripts/deploy.sh`.
  - None of that has been done yet.
- **Last checks (December 2026):**
  - The deployed code matches the October build.
  - No credentials were found in the code, the deployment package or the logs.
  - The OpenAI secret was replaced after the original key expired, and the new key was confirmed with a free API call.
  - An end-to-end ingestion run hasn't been re-tested since.

## Code layout

| Path | What it does |
|---|---|
| `kuberag/handler.py`, `lambda_function.py` | Lambda entry point: S3 event → ingest; JSON question → answer |
| `kuberag/ingest.py`, `chunking.py`, `embeddings.py`, `store.py` | S3 object → chunks → embeddings → Postgres (works with both table layouts) |
| `kuberag/retrieval.py`, `generation.py` | The live Lambda's original retrieval and answer prompt |
| `kuberag/corpus.py`, `search.py`, `rerank.py` | Section chunking, vector, keyword and hybrid (RRF) search, LLM rerank |
| `kuberag/answer.py` | Evidence gate, cited sources, citation and command checks, trace |
| `kuberag/credentials.py` | Env var locally, Secrets Manager in AWS |
| `evals/` | Question set, metrics, retrieval lab (`run.py`), answer eval (`answer_eval.py`), Inspector export |
| `site/` | The Retrieval Inspector (static) |
| `scripts/` | Lambda build and deploy, AWS hardening (dry run unless `--apply`) |
| `sql/` | Enhanced production schema (not applied) and the lab schema |

## Tests

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

S3, Postgres and OpenAI are faked, so the tests are free and need no credentials. CI runs them on every push.

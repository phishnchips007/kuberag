# KubeRAG

RAG over Kubernetes runbooks, focused on measured retrieval quality. Sister project to Spectra (same domain, different visual identity).

## Commands
- Install: `uv sync`
- Test: `uv run pytest` (free; S3, Postgres and OpenAI are faked)
- Lint/format: `uv run ruff check . && uv run ruff format --check .`
- Build the Lambda zip (local only): `scripts/build_lambda.sh`
- Deploy: `scripts/deploy.sh` (changes AWS IAM and Lambda; owner approval required)
- Harden AWS: `scripts/harden_aws.sh` (dry run; `--apply` changes AWS and needs owner approval)
- Inspector: `uv run --env-file .env python -m evals.export_inspector`, then `python3 -m http.server 8765 --directory site`

## Rules
- Never commit `.env` or secrets; never print secret values.
- Paid API calls (OpenAI), AWS or Neon changes, pushes and making anything public need the owner's approval.
- Commits use the GitHub noreply email set in this repo's local git config, with no AI attribution lines.
- Never fabricate metrics; every number comes from a committed script and its output.
- Owner is learning: explain new terms and commands in plain language.

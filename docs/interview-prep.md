# KubeRAG interview prep

> Written for the October 2026 MVP. Corrected after the December 2026 audit: the live table uses the simpler (legacy) schema, so ETag-based skipping is designed and tested but not active yet.

## 30-second project story

I built a small event-driven RAG system for Kubernetes troubleshooting. Markdown runbooks land in S3, an S3 event triggers Lambda, and Lambda chunks each file, creates `text-embedding-3-small` embeddings, and stores them in Neon Postgres with pgvector. At question time I embed the question, run cosine similarity search, and pass only the best runbook chunks to the answer model with an abstention rule and source IDs. I focused on a working, secure MVP: least-privilege S3 access, Secrets Manager references, idempotent ingestion, and a few tests around event parsing and grounded fallback behavior.

## Mock interview 1 — project and tradeoffs (8 minutes)

**Interviewer:** Walk me through KubeRAG.

**Strong answer:** Use the 30-second story above, then add that duplicate S3 events are safe: each event deletes and re-inserts that file's chunks in one transaction, so repeats never create duplicate rows. (Skipping unchanged files by ETag is built and tested, and switches on with the schema migration.)

**Interviewer:** Why Lambda, S3, and pgvector?

**Strong answer:** S3 is the source of truth, Lambda matches the event-driven and low-volume workload, and pgvector keeps metadata and vector search in one managed database. For a much larger corpus or stricter latency target, I would benchmark a dedicated vector service.

**Interviewer:** What would you improve next?

**Strong answer:** Add evaluation questions with expected source runbooks, a dead-letter queue, structured metrics for ingestion failures and retrieval quality, and an authenticated API endpoint. I would tune chunking and top-k using the eval set rather than guessing.

## Mock interview 2 — hallucinations and RAG (8 minutes)

**Interviewer:** What causes hallucinations?

**Strong answer:** The model predicts plausible text; it does not inherently verify truth. Hallucinations increase when the prompt lacks relevant evidence, retrieval returns weak context, or the model is pushed to answer despite uncertainty.

**Interviewer:** Does RAG eliminate hallucinations?

**Strong answer:** No. It reduces risk by supplying external evidence, but retrieval can miss the right document and the model can still misuse context. In KubeRAG I require answers to stay inside retrieved runbooks, allow abstention, and return source chunk IDs. The next step is measuring groundedness and retrieval recall on a small eval set.

**Interviewer:** How would you debug a bad answer?

**Strong answer:** Separate retrieval from generation. First inspect the retrieved chunks and similarity scores. If the right chunk is absent, fix ingestion, chunking, embeddings, or query formulation. If it is present but the answer is wrong, tighten the prompt, output structure, or model choice.

## Mock interview 3 — production and behavioral (8 minutes)

**Interviewer:** What production issue did you anticipate?

**Strong answer:** S3 can deliver events more than once, so ingestion cannot assume exactly-once delivery. Every event replaces that file's chunks in one transaction, so a repeat is harmless. Today a repeat still pays for re-embedding; the migrated schema stores the S3 ETag so an unchanged file is skipped before any paid call.

**Interviewer:** How did you secure it?

**Strong answer:** The Lambda role reads only the runbook prefix. OpenAI and Neon credentials are not in code or the zip; Lambda gets secret identifiers and reads the values at runtime. The Neon connection requires TLS, and the current code logs only record counts, never document text or secrets (a scan of the CloudWatch logs found no credentials).

**Interviewer:** Tell me about a tradeoff you made.

**Strong answer:** I reused one Lambda for ingestion and query handling to finish a demonstrable MVP quickly. It is simple and cheap, but ingestion and serving have different scaling and timeout needs. I would split them when traffic or operational requirements justify it.

## Questions to ask the interviewer

1. How does your team evaluate retrieval quality and groundedness before an LLM feature reaches production?
2. Where do you see the biggest gap today: data quality, model behavior, platform reliability, or product integration?
3. What would success look like in the first 60 to 90 days for this role?

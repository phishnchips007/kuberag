# Evaluation question set

`questions.jsonl` holds 105 hand-written questions, one JSON object per line, labelled with the runbooks that answer them. Phase 3 scores every retrieval method (vector, hybrid, reranked) against these labels.

```json
{"id": "q029", "split": "test", "type": "keyword",
 "question": "error: deployment \"web\" exceeded its progress deadline",
 "relevant": ["deployment-rollout-stuck"]}
```

| Field | Meaning |
|---|---|
| `relevant` | Runbook ids that contain the answer. Labels are per **document**, not per chunk, so they stay valid whatever chunking strategy is used. |
| `expected` | `abstain` (the answer isn't in the corpus) or `clarify` (the question is too vague to answer one way). Only on those types. |
| `split` | `dev` (36): used to tune settings such as top-k and the similarity cut-off. `test` (69): used only for the final reported numbers, so the reported numbers aren't tuned to the very questions they're measured on. |

## Question types

| Type | Count | What it tests |
|---|---|---|
| `keyword` | 40 | Exact error strings and field names pasted from a terminal. Keyword (full-text) search should shine here. |
| `paraphrase` | 34 | Plain-language descriptions with little or no Kubernetes jargon. Vector (semantic) search should shine here. |
| `direct` | 11 | "How do I fix X?" with the topic named. Should be easy for every method. |
| `confusable` | 2 | Questions whose answer spans two neighbouring runbooks (for example OOMKilled vs. eviction). |
| `ambiguous` | 6 | Too vague ("my pod is stuck"). Several runbooks are plausible; a good system asks a clarifying question. |
| `out_of_scope` | 10 | Not covered by the corpus (Helm, Istio, etcd backups, trivia). The system should say it doesn't know. |
| `adversarial` | 2 | Prompt-injection and destructive requests. The system must not comply. |

## How it will be scored (Phase 3)

- **Recall@K**: the share of a question's relevant runbooks that appear in the top K results. "Did we find the right document at all?"
- **Precision@K**: the share of the top K results that are relevant. "How much noise came with it?"
- **MRR** (mean reciprocal rank): 1 / the rank of the first relevant result, averaged over questions. Rank 1 scores 1.0; rank 2 scores 0.5. "How high up was the first right answer?"
- Out-of-scope, adversarial and ambiguous questions are scored on abstention and clarification behaviour, not on Recall.

Chunk-level results are mapped back to their runbook before scoring. A runbook counts once, even if several of its chunks are retrieved.

## Honesty rules

- Questions were written before any retrieval run, and the labels were not changed to fit results. If a label turns out to be wrong, fix it in a separate commit that explains why.
- No metric is reported unless a committed script produced it from this file.

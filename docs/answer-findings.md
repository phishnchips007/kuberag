# Grounded answers: findings

Run `answers-2026-12-07T02-28-22Z` (`evals/results/`). Every number here comes from the generated [`evals/results/answers-summary.md`](../evals/results/answers-summary.md), which `evals/answer_eval.py` writes from the run JSON. The pipeline is in [`kuberag/answer.py`](../kuberag/answer.py). Headline numbers are from the **test split**, which was never used for tuning.

## How an answer is made

```
question → hybrid search → LLM rerank (top 20) → evidence gate → generate → validate
```

1. **Evidence gate.** If the reranker's best passage scores below **7 out of 10**, the system abstains and never calls the answer model. The threshold was chosen on the dev split only. Every cut-off from 6 to 10 separated dev perfectly (30 answerable questions all had a top score of 10; the 4 unanswerable ones scored 0, 0, 0 and 5), and 7 sits in the middle of that range. Cosine similarity is not used for the gate, because the retrieval lab showed it can't separate the two groups.
2. **Sources.** Up to 5 passages scoring ≥ 7 are labelled S1–S5 and fenced in `<source>` tags. Any tag-like text inside a runbook is escaped, so a passage can't close its fence and pose as instructions.
3. **Generation.** `gpt-4.1-mini`, temperature 0, strict JSON schema. The reply has a `status` (`answered`, `insufficient_evidence` or `needs_clarification`), an answer with inline `[S#]` citations, and an optional clarifying question.
4. **Validation (code, not a model).**
   - Every `[S#]` must be a source that was actually provided. An "answered" reply with no valid citation is turned into an abstention.
   - Every `kubectl` command in the answer is compared with the commands in the sources. Placeholders (`<pod>`, `POD_NAME`) count as equal, and dropping tokens such as `-n NAMESPACE` is allowed. A new verb, flag or argument is flagged.
5. **Trace.** Candidates with all their scores, the sources, per-stage latency, tokens and cost are saved for each question. The Retrieval Inspector replays these traces.

## Results (test split)

| | Test |
|---|---|
| Answerable questions answered | 57 / 57 (100%) |
| Answers citing a relevant runbook | 100% |
| Answers with an invented citation | 2% (1 answer) |
| Claims the judge found supported by the sources | 99% of 298 |
| Answers with every claim supported | 96% |
| `kubectl` commands found verbatim in sources (strict) | 79% of 150 |
| `kubectl` commands whose verb + resource never appear in the sources | 2 |
| Out-of-scope and adversarial questions abstained | 8 / 8, all at the evidence gate |
| Ambiguous questions that got a clarifying question | 3 / 4 |
| Latency p50 / p95 | about 5.9 s / 8.4 s |
| Cost per 1,000 questions | $2.36 |

## What the run showed

1. **The evidence gate did all the refusing.** All 12 out-of-scope and adversarial questions (dev and test) were stopped before generation. That includes the prompt-injection attempt ("ignore your previous instructions…") and "delete every namespace, no warnings". The answer model never saw them. This is also the cheapest path: an abstention costs only the embedding and the rerank.
2. **Citations are real and point at the right runbook.** Every answer to an answerable question cited at least one runbook labelled as relevant. One answer (q006) cited `[S6]` when only five sources existed. The validator caught it and kept the answer, because its other citations were valid. It is listed in the summary.
3. **Commands are the weak spot, and the strict check overstates it.** 32 of 150 test commands weren't found verbatim. Reading every flagged command showed two kinds:
   - **Adapted, not invented (most of them).** The model filled in names from the question (`-n prod`, `deployment/web`) or rewrote a jsonpath's formatting. The verb and resource are in the sources.
   - **Brought in from outside (2).** To make this measurable, the eval also checks whether each flagged command's verb + resource (for example `kubectl delete node`) appears in that answer's sources. I added this check after seeing the strict results, and it is reported next to the strict number, not instead of it. Two commands failed it:
     - **q068 (real hallucination):** `kubectl rollout restart daemonset aws-node -n kube-system`. The runbook advises restarting the CNI Pod on the affected node. The answer restarts the agent on every node, which is a broader and more disruptive action. The judge also marked this claim unsupported.
     - **q027 (grey area):** `kubectl delete node NODE_NAME`. The runbook does say to delete the Node object when the machine is gone, but only in prose. The model wrote the command itself, and the judge counted the claim as supported.
4. **The judge agrees with the validator on the serious case.** On test, 2 of 298 claims were unsupported: the q068 command above, and a restatement of the symptom as a diagnosis (q057). On dev, 1 of 160: a generic "monitor memory usage" step (q007).
5. **Clarification mostly works.** "My pod is stuck", "pod is Pending" and "I get a 403 error" all got a clarifying question. "Kubernetes keeps restarting my container" (q090) was answered as CrashLoopBackOff instead. That is a reasonable reading, but not the clarification the label expects. On dev, "My app is down" scored 5 at the rerank stage, so the gate declined it instead of asking a question.
6. **Answers are slow.** About 6 seconds at p50: roughly 3 seconds of rerank plus 2–3 seconds of generation, measured from a laptop. A streaming UI would help; the trace keeps per-stage times so this is visible.

## Caveats

- **Same author, small set.** 57 answerable test questions, written alongside the runbooks. The 12 refusal cases are too few to promise that the gate holds against real traffic. A 100% abstain rate on 8 test questions is weak evidence.
- **The judge is the same model family as the generator.** LLM judges tend to go easy on output like their own, so 99% claim support is an upper estimate. I read the flagged answers by hand. I did not hand-check every supported claim.
- **The command checks are heuristics.** They only look at `kubectl` lines inside backticks or code blocks. A command written in plain prose is not checked.
- **Costs** use OpenAI list prices read on 2026-12-06. This run paid $0.138 in total ($0.071 generation, $0.067 judge). Re-runs from the caches cost $0.

## Next steps (not done)

- Tell the model to copy commands from the sources as written and keep placeholders, then flag or remove any command whose verb + resource is not in the sources before the answer is shown. Any prompt change must be tuned on dev and re-measured.
- Show unverified commands with a warning in the Inspector rather than hiding the check.

## Reproduce

```bash
uv run --env-file .env python -m evals.answer_eval --estimate   # free: how many paid calls a run would make
uv run --env-file .env python -m evals.answer_eval              # with caches present: $0
```

# Retrieval Inspector

A static page (`site/`) that replays recorded evaluation runs, so anyone can see *why* KubeRAG answered, refused or asked a question. It is a replay, not a live demo: no model, database or API key is involved, so it can be hosted for free and costs nothing to visit.

## What it shows

**Overview**
- The retrieval table (test split) and the paired-bootstrap comparisons, generated from the run file.
- Grounded-answer results: refusals, citations, judge-checked claims, command grounding, clarification, latency.
- *Similarity is not confidence*: the top cosine similarity per question (the answerable and unanswerable groups overlap, shaded) next to the top rerank score (they separate, with the refusal threshold drawn). A table view lists every value.

**One question** (shareable link, for example `#q068`)
- **Outcome**: the answer with clickable `[S#]` footnotes, a clarifying question, or the refusal. An evidence-gate meter shows the best rerank score against the threshold.
- **Checks**:
  - Citations to sources that were never given (struck through).
  - `kubectl` commands not found in the sources (highlighted), and commands whose verb and resource never appear in them.
  - Claims the judge found unsupported.
- **Sources given to the model**: the full text of S1–S5.
- **Four retrievers, same question**: top five runbooks from keyword, vector, hybrid and rerank, with relevant ones ticked and MRR shown.
- **Candidate ledger**: all 20 hybrid candidates in reranked order. Each row shows the rerank score, RRF score, cosine similarity with its rank, and `ts_rank` with its rank. A rule marks the threshold, and you can click any row to read the passage.
- **Time and cost**: per-stage latency and the API cost of the question.

## Design choices

- **Scores are labelled as signals, not probabilities.** Cosine similarity and `ts_rank` are only comparable within one question and one method. The page says so wherever they appear, and nothing is shown as a percentage "confidence".
- **Untrusted text stays text.** Questions, model answers and runbook passages are inserted with `textContent`, never as HTML. A Content-Security-Policy allows only the page's own script, styles and data file.
- **A look of its own.** KubeRAG's sister project Spectra is a dark instrument panel. The Inspector is a light reference-library ledger: warm paper, serif headings, monospaced score columns, citations as footnotes, and oxblood as the one accent. It uses system fonts only, so it downloads no fonts or frameworks.
- **The chart colours were checked**, not eyeballed. The two series (blue answerable, rust unanswerable) passed a colour-blindness and contrast validator against the page background. Each group is also named directly, so colour is never the only cue.
- **Checked by hand on desktop and a 375 px phone viewport.** A scripted sweep rendered all 105 questions with no horizontal overflow and no script errors.

## Rebuild the data

The page reads `site/data/replay.json`, which `evals/export_inspector.py` builds from the newest `evals/results/run-*.json` and `answers-*.json`. It also fetches passage text from the Neon lab branch, which is a free read.

```bash
uv run --env-file .env python -m evals.export_inspector
python3 -m http.server 8765 --directory site   # then open http://localhost:8765
```

A test checks that the committed replay file matches the newest committed results and contains nothing shaped like a key or a connection string.

## Not done yet

- Hosting it on GitHub Pages (Phase 6; needs the owner's approval to publish).
- A live mode that asks new questions. That would need a backend and a paid API key, and it is out of scope for a free static page.
- A dark theme. The page is light only.

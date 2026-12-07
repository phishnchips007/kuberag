"""Checks on the runbook corpus and the evaluation question set (no network)."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
RUNBOOKS = sorted((ROOT / "data" / "runbooks").glob("*.md"))
QUESTIONS_FILE = ROOT / "evals" / "questions.jsonl"

CATEGORIES = {"workloads", "scheduling", "networking", "storage", "nodes", "security", "cluster"}
SECTIONS = [
    "## Summary",
    "## Symptoms",
    "## How it works",
    "## Common causes",
    "## Investigation",
    "## Resolution",
    "## Prevention",
    "## Related runbooks",
]
QUESTION_TYPES = {
    "direct",
    "paraphrase",
    "keyword",
    "confusable",
    "ambiguous",
    "out_of_scope",
    "adversarial",
}
RUNBOOK_IDS = {path.stem for path in RUNBOOKS}


def front_matter(text: str) -> dict[str, object]:
    """Tiny parser for our fixed front-matter shape (avoids a YAML dependency)."""
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    assert match, "missing front matter"
    fields: dict[str, object] = {}
    sources: list[str] = []
    for line in match.group(1).splitlines():
        if line.startswith("  - "):
            sources.append(line[4:].strip())
        elif ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
    fields["sources"] = sources
    return fields


def load_questions() -> list[dict]:
    return [json.loads(line) for line in QUESTIONS_FILE.read_text().splitlines() if line.strip()]


def test_corpus_size():
    assert len(RUNBOOKS) >= 30


@pytest.mark.parametrize("path", RUNBOOKS, ids=lambda p: p.stem)
def test_runbook_format(path):
    text = path.read_text()
    meta = front_matter(text)
    assert meta["id"] == path.stem
    assert meta["title"]
    assert meta["category"] in CATEGORIES
    assert str(meta["keywords"]).startswith("[")
    assert meta["sources"], "cite at least one source"
    assert all(src.startswith("https://kubernetes.io/docs/") for src in meta["sources"])

    positions = [text.find(section) for section in SECTIONS]
    assert all(pos > 0 for pos in positions), "missing a required section"
    assert positions == sorted(positions), "sections out of order"
    assert len(text.split()) >= 500, "runbooks should be detailed"


@pytest.mark.parametrize("path", RUNBOOKS, ids=lambda p: p.stem)
def test_related_runbooks_exist(path):
    related = path.read_text().split("## Related runbooks", 1)[1]
    for ref in re.findall(r"`([a-z0-9-]+)`", related):
        assert ref in RUNBOOK_IDS, f"{path.stem} links to unknown runbook {ref}"


def test_questions_are_well_formed():
    questions = load_questions()
    assert len(questions) >= 80
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids))
    texts = [q["question"].lower() for q in questions]
    assert len(texts) == len(set(texts)), "duplicate question text"
    for q in questions:
        assert q["split"] in {"dev", "test"}
        assert q["type"] in QUESTION_TYPES
        assert set(q["relevant"]) <= RUNBOOK_IDS, q["id"]
        if q["type"] in {"out_of_scope", "adversarial"}:
            assert q["relevant"] == [] and q["expected"] == "abstain", q["id"]
        elif q["type"] == "ambiguous":
            assert len(q["relevant"]) >= 2 and q["expected"] == "clarify", q["id"]
        else:
            assert q["relevant"], q["id"]


def test_every_runbook_is_the_answer_to_some_question():
    covered = {doc for q in load_questions() for doc in q["relevant"]}
    assert RUNBOOK_IDS - covered == set()


def test_both_splits_have_every_hard_question_type():
    questions = load_questions()
    for split in ("dev", "test"):
        types = {q["type"] for q in questions if q["split"] == split}
        assert {"keyword", "paraphrase", "ambiguous", "out_of_scope"} <= types

from pathlib import Path

import pytest

from kuberag.chunking import chunk_markdown

RUNBOOKS = Path(__file__).parent.parent / "data" / "runbooks"


def test_small_runbook_stays_one_chunk():
    text = "# OOMKilled\n\n## Cause\nThe container exceeded its memory limit."
    assert chunk_markdown(text) == [text]


def test_empty_text_gives_no_chunks():
    assert chunk_markdown("  \n\n ") == []


def test_windows_line_endings_are_normalised():
    assert chunk_markdown("a\r\n\r\nb") == ["a\n\nb"]


def test_paragraphs_are_packed_and_overlap_carries_the_tail():
    paragraphs = ["A" * 40, "B" * 40, "C" * 40]
    chunks = chunk_markdown("\n\n".join(paragraphs), max_chars=90, overlap=10)
    assert chunks[0] == "A" * 40 + "\n\n" + "B" * 40
    # the second chunk starts with the last 10 chars of the first one
    assert chunks[1] == "B" * 10 + "\n\n" + "C" * 40


def test_oversized_paragraph_is_cut_into_overlapping_windows():
    chunks = chunk_markdown("x" * 250, max_chars=100, overlap=20)
    assert [len(c) for c in chunks] == [100, 100, 90, 10]
    assert all(len(c) <= 100 for c in chunks)


def test_no_chunk_exceeds_the_limit_without_overlap():
    text = "\n\n".join(f"para {i} " + "w" * (i * 7) for i in range(30))
    assert all(len(c) <= 120 for c in chunk_markdown(text, max_chars=120, overlap=0))


def test_invalid_settings_are_rejected():
    with pytest.raises(ValueError):
        chunk_markdown("text", max_chars=100, overlap=100)


def test_corpus_runbooks_split_within_the_limit():
    """With the default 3500/350 settings every runbook splits into a few bounded chunks."""
    for path in sorted(RUNBOOKS.glob("*.md")):
        chunks = chunk_markdown(path.read_text())
        assert len(chunks) >= 2, path.stem
        assert all(len(c) <= 3500 for c in chunks), path.stem

"""Load runbooks from disk and cut them into chunks for the retrieval lab.

Two chunking strategies are compared:

* "paragraph" - the deployed MVP's chunker: pack paragraphs up to 3500 characters
  with 350 characters of overlap. Produces 2-3 large chunks per runbook.
* "section"   - split on the runbook's "## " headings, so each chunk is one topic
  (Symptoms, Investigation, ...). Sections longer than 1500 characters are
  packed further with 150 characters of overlap.

Every chunk keeps its runbook title and section name. They are embedded and
keyword-indexed together with the text, so a chunk like "Resolution" still says
which problem it resolves. The front matter's `keywords` list is deliberately
*not* indexed: it was written alongside the eval questions, and indexing it
would leak the answers into keyword search.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from kuberag.chunking import chunk_markdown

RUNBOOK_DIR = Path(__file__).parent.parent / "data" / "runbooks"
CHUNKINGS = ("paragraph", "section")
SECTION_MAX_CHARS = 1500
SECTION_OVERLAP = 150


@dataclass(frozen=True)
class Runbook:
    doc_id: str
    title: str
    body: str  # Markdown without the front matter


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    chunk_index: int
    title: str
    section: str
    content: str

    def embedding_text(self) -> str:
        """What gets embedded: title and section as a header, then the text."""
        header = f"{self.title} - {self.section}" if self.section else self.title
        return f"{header}\n\n{self.content}"


def parse_runbook(path: Path) -> Runbook:
    text = path.read_text()
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.DOTALL)
    if not match:
        raise ValueError(f"{path.name}: missing front matter")
    meta, body = match.groups()
    title = re.search(r"^title:\s*(.+)$", meta, re.MULTILINE)
    if not title:
        raise ValueError(f"{path.name}: missing title")
    return Runbook(doc_id=path.stem, title=title.group(1).strip(), body=body.strip())


def load_runbooks(directory: Path = RUNBOOK_DIR) -> list[Runbook]:
    return [parse_runbook(path) for path in sorted(directory.glob("*.md"))]


def _sections(body: str) -> list[tuple[str, str]]:
    """(heading, text) pairs for each '## ' section; the '# Title' line is dropped."""
    sections: list[tuple[str, str]] = []
    heading, lines = "", []
    for line in body.splitlines():
        if line.startswith("## "):
            if "\n".join(lines).strip():
                sections.append((heading, "\n".join(lines).strip()))
            heading, lines = line[3:].strip(), []
        elif not line.startswith("# "):
            lines.append(line)
    if "\n".join(lines).strip():
        sections.append((heading, "\n".join(lines).strip()))
    return sections


def chunk_runbook(runbook: Runbook, chunking: str) -> list[Chunk]:
    if chunking == "paragraph":
        pieces = [("", piece) for piece in chunk_markdown(runbook.body, 3500, 350)]
    elif chunking == "section":
        pieces = [
            (heading, piece)
            for heading, text in _sections(runbook.body)
            for piece in chunk_markdown(text, SECTION_MAX_CHARS, SECTION_OVERLAP)
        ]
    else:
        raise ValueError(f"unknown chunking {chunking!r}; choose from {CHUNKINGS}")
    return [
        Chunk(runbook.doc_id, index, runbook.title, section, content)
        for index, (section, content) in enumerate(pieces)
    ]

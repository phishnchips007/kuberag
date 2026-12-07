"""Split a Markdown runbook into chunks small enough to embed.

Strategy (unchanged from the deployed MVP): pack whole paragraphs (blank-line
separated) into a chunk until the next one would push it past `max_chars`.
When a chunk is closed, its last `overlap` characters are repeated at the start
of the next one, so a sentence near the boundary is findable from both sides.
A single paragraph longer than `max_chars` is cut into fixed windows that overlap.

With the defaults (3500 / 350) every current runbook (< 900 chars) is one chunk.
"""

from __future__ import annotations

from kuberag.config import settings


def chunk_markdown(
    text: str, max_chars: int | None = None, overlap: int | None = None
) -> list[str]:
    max_chars = settings().max_chunk_chars if max_chars is None else max_chars
    overlap = settings().chunk_overlap_chars if overlap is None else overlap
    if max_chars <= 0 or not 0 <= overlap < max_chars:
        raise ValueError("need max_chars > 0 and 0 <= overlap < max_chars")

    cleaned = text.replace("\r\n", "\n").strip()
    if not cleaned:
        return []

    paragraphs = [part.strip() for part in cleaned.split("\n\n") if part.strip()]
    chunks: list[str] = []
    current = ""

    def push(value: str) -> None:
        value = value.strip()
        if value:
            chunks.append(value)

    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            push(current)
            current = ""
            step = max_chars - overlap
            for start in range(0, len(paragraph), step):
                push(paragraph[start : start + max_chars])
            continue

        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) <= max_chars:
            current = candidate
        else:
            push(current)
            tail = current[-overlap:] if overlap else ""
            current = f"{tail}\n\n{paragraph}".strip()

    push(current)
    return chunks

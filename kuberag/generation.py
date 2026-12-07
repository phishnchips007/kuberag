"""Grounded answer generation (unchanged from the deployed MVP; reworked in Phase 4)."""

from __future__ import annotations

from typing import Any

from kuberag import embeddings, retrieval
from kuberag.config import settings

NO_ANSWER = "I don't have enough information in the indexed runbooks to answer that."

INSTRUCTIONS = (
    "You answer Kubernetes operations questions using only the supplied runbook context. "
    "If the context does not support the answer, say you do not have enough information. "
    "Cite supporting chunks inline exactly as [source_key#chunk_index]. Do not invent commands."
)


def answer_question(question: str, top_k: int | None = None) -> dict[str, Any]:
    cfg = settings()
    top_k = cfg.top_k if top_k is None else top_k
    matches = [
        item
        for item in retrieval.retrieve(question, top_k)
        if item["similarity"] >= cfg.min_similarity
    ]
    if not matches:
        return {"answer": NO_ANSWER, "sources": []}

    context = "\n\n".join(
        f"[{item['source_key']}#{item['chunk_index']}]\n{item['content']}" for item in matches
    )
    response = embeddings.openai_client().responses.create(
        model=cfg.answer_model,
        instructions=INSTRUCTIONS,
        input=f"Question:\n{question}\n\nRunbook context:\n{context}",
    )
    return {
        "answer": response.output_text,
        "sources": [
            {
                "source_key": item["source_key"],
                "chunk_index": item["chunk_index"],
                "similarity": round(item["similarity"], 4),
            }
            for item in matches
        ],
    }

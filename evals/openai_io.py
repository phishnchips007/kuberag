"""Paid OpenAI calls for the lab, with a local cache so each text is paid for once.

The cache (evals/.cache/, gitignored) maps sha256(model, dims, text) to the
vector, its token count and the latency of the call that produced it. Re-runs
of the evaluation then cost nothing for embeddings, while the reported latency
is still a real measured network call.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

EMBED_MODEL = "text-embedding-3-small"
EMBED_DIMS = 1536

# USD per 1M tokens, standard tier, read from https://developers.openai.com/api/docs/pricing
# on 2026-12-06. Re-check before quoting costs.
PRICES = {
    "text-embedding-3-small": {"input": 0.02, "output": 0.0},
    "gpt-4.1-mini": {"input": 0.40, "output": 1.60},
}

CACHE_FILE = Path(__file__).parent / ".cache" / "embeddings.jsonl"


def cost_usd(model: str, input_tokens: int, output_tokens: int = 0) -> float:
    price = PRICES[model]
    return (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000


def client():
    from openai import OpenAI

    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set; run with `uv run --env-file .env ...`")
    return OpenAI()


def _key(text: str) -> str:
    return hashlib.sha256(f"{EMBED_MODEL}|{EMBED_DIMS}|{text}".encode()).hexdigest()


class EmbeddingCache:
    def __init__(self, path: Path = CACHE_FILE):
        self.path = path
        self.entries: dict[str, dict] = {}
        if path.exists():
            for line in path.read_text().splitlines():
                entry = json.loads(line)
                self.entries[entry["key"]] = entry
        self.paid_tokens = 0  # tokens actually sent to OpenAI by this process

    def _save(self, entry: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as handle:
            handle.write(json.dumps(entry) + "\n")
        self.entries[entry["key"]] = entry

    def embed_many(self, api, texts: list[str], batch: int = 64) -> list[dict]:
        """Embed texts in batches (used for the corpus). Latency is per batch, not reported."""
        missing = list(dict.fromkeys(t for t in texts if _key(t) not in self.entries))
        for start in range(0, len(missing), batch):
            chunk = missing[start : start + batch]
            began = time.perf_counter()
            response = api.embeddings.create(model=EMBED_MODEL, input=chunk, dimensions=EMBED_DIMS)
            ms = (time.perf_counter() - began) * 1000
            self.paid_tokens += response.usage.total_tokens
            per_item_tokens = response.usage.total_tokens / len(chunk)
            for item in sorted(response.data, key=lambda d: d.index):
                self._save(
                    {
                        "key": _key(chunk[item.index]),
                        "vector": item.embedding,
                        "tokens": per_item_tokens,
                        "ms": ms,
                        "batched": True,
                    }
                )
        return [self.entries[_key(t)] for t in texts]

    def embed_one(self, api, text: str) -> dict:
        """Embed a single question with its own call, so its latency is realistic."""
        key = _key(text)
        if key not in self.entries:
            began = time.perf_counter()
            response = api.embeddings.create(model=EMBED_MODEL, input=[text], dimensions=EMBED_DIMS)
            ms = (time.perf_counter() - began) * 1000
            self.paid_tokens += response.usage.total_tokens
            self._save(
                {
                    "key": key,
                    "vector": response.data[0].embedding,
                    "tokens": response.usage.total_tokens,
                    "ms": ms,
                    "batched": False,
                }
            )
        return self.entries[key]

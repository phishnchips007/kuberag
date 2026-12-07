"""Append-only JSONL caches for paid API results, so each input is paid for once.

Each line is one entry with a "key": sha256 of the inputs that produced it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def cache_key(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


class JsonlCache:
    def __init__(self, path: Path):
        self.path = path
        self.entries: dict[str, dict] = {}
        self.new: list[dict] = []  # entries written (paid for) by this process
        if path.exists():
            for line in path.read_text().splitlines():
                entry = json.loads(line)
                self.entries[entry["key"]] = entry

    def __contains__(self, key: str) -> bool:
        return key in self.entries

    def put(self, entry: dict) -> dict:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as handle:
            handle.write(json.dumps(entry) + "\n")
        self.entries[entry["key"]] = entry
        self.new.append(entry)
        return entry

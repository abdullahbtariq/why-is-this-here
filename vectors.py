"""Embedding search over commits, using a small model in Ollama.

Vectors are only computed by `python why.py embed`, so a search never starts minutes of CPU work.
"""
from __future__ import annotations

import json
import os
import urllib.request
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

MODEL = os.environ.get("WHY_MODEL", "all-minilm")
# Not "localhost": on Windows that can try IPv6 first and add two seconds to every request.
URL = os.environ.get("WHY_OLLAMA_URL", "http://127.0.0.1:11434")
BATCH = 64
# Some models are trained with a prefix that separates questions from documents: (query, document).
PREFIXES = {
    "nomic-embed-text": ("search_query: ", "search_document: "),
    "embeddinggemma": ("task: search result | query: ", "title: none | text: "),
    "qwen3-embedding": ("Instruct: Find the git commit that made this change\nQuery: ", ""),
}


def prefix(kind: int) -> str:
    return PREFIXES.get(MODEL.split(":")[0], ("", ""))[kind]


def embed(texts: list[str], timeout: float = 300) -> np.ndarray:
    """Unit-length vectors, so a dot product is the cosine similarity."""
    import numpy as np

    body = json.dumps({"model": MODEL, "input": texts, "truncate": True}).encode()
    request = urllib.request.Request(f"{URL}/api/embed", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        vectors = np.array(json.load(response)["embeddings"], dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def load(cache: Path) -> dict[str, np.ndarray]:
    import numpy as np

    if not cache.exists():
        return {}
    try:
        with np.load(cache) as saved:
            return dict(zip(saved["shas"].tolist(), saved["vectors"]))
    except (ValueError, EOFError, KeyError, zipfile.BadZipFile):  # damaged: search by words, and `embed` starts again
        return {}


def build(cache: Path, texts: dict[str, str]) -> int:
    """Embed the text of commits that have no vector yet. Saves as it goes, so it can be stopped and resumed."""
    import numpy as np

    have = load(cache)
    todo = [sha for sha in texts if sha not in have]
    cache.parent.mkdir(parents=True, exist_ok=True)
    for start in range(0, len(todo), BATCH):
        batch = todo[start:start + BATCH]
        found = embed([prefix(1) + texts[sha] for sha in batch]).astype(np.float16)
        have.update(zip(batch, found))
        done = start + len(batch)
        if done == len(todo) or start // BATCH % 10 == 9:
            partial = cache.with_suffix(".tmp.npz")
            np.savez(partial, shas=np.array(list(have)), vectors=np.stack(list(have.values())))
            partial.replace(cache)
            print(f"{done}/{len(todo)} commits embedded", flush=True)
    return len(todo)


@lru_cache(maxsize=2)
def matrix(cache: Path, changed: int) -> tuple[list[str], np.ndarray]:
    """All vectors as one array, kept in memory until the file changes."""
    import numpy as np

    have = load(cache)
    if not have:
        return [], np.empty((0, 0))
    return list(have), np.stack(list(have.values())).astype(np.float32)


def rank(cache: Path, query: str, limit: int) -> list[tuple[str, float]]:
    """The commits closest in meaning to the query, and their cosine similarity. Empty if there are no vectors or Ollama isn't running."""
    if not cache.exists():
        return []
    try:
        question = embed([prefix(0) + query], timeout=20)[0]
    except (ImportError, OSError):
        return []
    return nearest(cache, question, limit)


def nearest(cache: Path, question: np.ndarray, limit: int) -> list[tuple[str, float]]:
    import numpy as np

    shas, vectors = matrix(cache, cache.stat().st_mtime_ns)
    if not shas:
        return []
    scores = vectors @ question
    return [(shas[i], float(scores[i])) for i in np.argsort(-scores)[:limit]]

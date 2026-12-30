"""Search by meaning. A small model turns each commit into a vector, and commits close to the question are found.

The built-in model is a table of word vectors (potion-code-16M-v2, MIT licence). A text's vector is the average of its words, so
it needs no GPU, no server and no waiting: ten thousand commits take about a second. A larger model in Ollama finds a bit more:
set WHY_MODEL to its name and run `why.py embed` once per repo.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
import urllib.request
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

MODEL = os.environ.get("WHY_MODEL", "")  # empty: the built-in one
# Not "localhost": on Windows that can try IPv6 first and add two seconds to every request.
URL = os.environ.get("WHY_OLLAMA_URL", "http://127.0.0.1:11434")
BATCH = 64
# Some models are trained with a prefix that separates questions from documents: (query, document).
PREFIXES = {
    "nomic-embed-text": ("search_query: ", "search_document: "),
    "embeddinggemma": ("task: search result | query: ", "title: none | text: "),
    "qwen3-embedding": ("Instruct: Find the git commit that made this change\nQuery: ", ""),
}
# The built-in model: a fixed version, checked after the download, so that nobody can swap it.
HOME = Path(os.environ.get("WHY_HOME") or Path.home() / ".cache" / "why-is-this-here")
SOURCE = "https://huggingface.co/minishlab/potion-code-16M-v2/resolve/e9d2a44ca6a05ac6685f3b23709ea57eb7352d5b/"
FILES = {
    "tokenizer.json": "107bbdcbad4bff1d299b7a4c3a2fb17c52890688b7dd0e4c9deab79d3c4f3d45",
    "model.safetensors": "75cf7a6c2171b230ad19b1e7d8e0b1aee86da5a02af8e7cacedd9921d227623c",
}


def installed() -> bool:
    return all((HOME / name).exists() for name in FILES)


def download() -> None:
    """Get the built-in model (33 MB) once for all repos."""
    HOME.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        if (HOME / name).exists():
            continue
        with urllib.request.urlopen(SOURCE + name, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise OSError(f"{name} is not the expected file")
        partial = HOME / f"{name}.tmp"
        partial.write_bytes(data)
        partial.replace(HOME / name)


@lru_cache(maxsize=1)
def table() -> tuple[dict[str, int], np.ndarray]:
    """The built-in model: a number for each piece of a word, and a vector for each number."""
    import numpy as np

    raw = (HOME / "model.safetensors").read_bytes()
    start = 8 + int.from_bytes(raw[:8], "little")
    info = json.loads(raw[8:start])["embeddings"]
    vectors = np.frombuffer(raw, np.float16, offset=start).reshape(info["shape"]).astype(np.float32)
    return json.loads((HOME / "tokenizer.json").read_text(encoding="utf-8"))["model"]["vocab"], vectors


@lru_cache(maxsize=200_000)
def pieces(word: str) -> tuple[int, ...]:
    """Split a word into the longest pieces the model knows (WordPiece). Nothing if part of it is unknown."""
    vocab, found, start = table()[0], [], 0
    while start < len(word) <= 100:
        end = next((e for e in range(len(word), start, -1) if ("##" if start else "") + word[start:e] in vocab), None)
        if end is None:
            return ()
        found.append(vocab[("##" if start else "") + word[start:end]])
        start = end
    return tuple(found)


def average(texts: list[str]) -> np.ndarray:
    """Unit-length vectors from the built-in model."""
    import numpy as np

    vectors = table()[1]
    found = np.zeros((len(texts), vectors.shape[1]), np.float32)
    for row, text in enumerate(texts):
        text = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn") if not text.isascii() else text.lower()
        if ids := [i for word in re.findall(r"[^\W_]+|[^\w\s]|_", text) for i in pieces(word)]:
            found[row] = vectors[ids].mean(axis=0)
    return found / np.maximum(np.linalg.norm(found, axis=1, keepdims=True), 1e-9)


def prefix(kind: int) -> str:
    return PREFIXES.get(MODEL.split(":")[0], ("", ""))[kind]


def embed(texts: list[str], timeout: float = 300) -> np.ndarray:
    """Unit-length vectors from the model in Ollama, so a dot product is the cosine similarity."""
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
    """All saved vectors as one array, kept in memory until the file changes."""
    import numpy as np

    have = load(cache)
    if not have:
        return [], np.empty((0, 0))
    return list(have), np.stack(list(have.values())).astype(np.float32)


def rank(cache: Path, query: str, limit: int) -> list[tuple[str, float]]:
    """The commits closest in meaning, using the vectors from `embed`. Empty if there are none or Ollama isn't running."""
    if not cache.exists():
        return []
    try:
        question = embed([prefix(0) + query], timeout=20)[0]
    except (ImportError, OSError):
        return []
    return nearest(*matrix(cache, cache.stat().st_mtime_ns), question, limit)


def nearest(shas: list[str], vectors: np.ndarray, question: np.ndarray, limit: int) -> list[tuple[str, float]]:
    """Commit ids and their cosine similarity to the question, best first."""
    import numpy as np

    if not shas:
        return []
    scores = vectors @ question
    best: dict[str, float] = {}
    for i in np.argsort(-scores):
        best.setdefault(shas[i], float(scores[i]))  # a commit can have several vectors: the closest one counts
        if len(best) == limit:
            break
    return list(best.items())

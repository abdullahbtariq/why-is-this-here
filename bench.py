"""Test a local model on this tool's questions, and get a small file with the results to share.

  python bench.py qwen3:8b               a chat model: can it find the right commit, using the tool? 50 questions
  python bench.py qwen3-embedding:8b     an embedding model: how good is the search with it? 586 questions in 3 wordings
  python bench.py qwen3:8b --first 5     a quick try, marked as incomplete in the file

It needs git, Python 3.10+, numpy (pip install numpy) and Ollama with the model already pulled. It downloads public open-source
projects into .eval/ and asks about those only. Nothing is uploaded: you decide whether to attach the file to a GitHub issue.
The file holds the model's name and size, the scores and the time taken. It says nothing about you or your computer.
Stop it whenever you like: run the same command again and it goes on.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from contextlib import suppress
from pathlib import Path

import clues
import eval as retrieval
import finding
import vectors
import why

RESULTS = Path("results")
PROJECTS = {p.name: p for p in retrieval.ROUND_4 if p.name in ("urllib3", "sidekiq", "ripgrep")}  # Prometheus takes hours to embed
STEPS = 30  # tool calls per question
CONTEXT = 32_768  # tokens. Ollama's own default is too short for a few search results
ISSUES = "https://github.com/abdullahbtariq/why-is-this-here/issues/new"


def ollama(path: str, body: dict, timeout: float = 1800) -> dict:
    request = urllib.request.Request(f"{vectors.URL}/api/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        raise why.WhyError(f"Ollama says: {e.read().decode('utf-8', 'replace')[:300]}") from e
    except OSError as e:
        raise why.WhyError(f"could not reach Ollama at {vectors.URL}. Is it running? ({e})") from e


def tool(name: str, about: str, run, **params: str) -> tuple[dict, object]:
    kinds = {k: {"type": "integer" if k == "line" else "string", "description": v} for k, v in params.items()}
    return {"type": "function", "function": {"name": name, "description": about, "parameters": {
        "type": "object", "properties": kinds, "required": list(params)}}}, run


def tools(repo: Path) -> dict[str, tuple[dict, object]]:
    """The same tools that Claude gets from the MCP server."""
    at = {"file": "path from the repo root", "line": "line number"}
    found = [
        tool("search_history", "Search commit messages, file paths and changed code, by words and by meaning.",
             lambda query: why.search_text(repo, query), query="a few words"),
        tool("show_commit", "Full message and diff of one commit.", lambda sha: why.show(repo, sha), sha="commit id"),
        tool("why_line", "The code around one line, then the commits that shaped it.", lambda file, line: why.explain(repo, file, int(line)), **at),
        tool("find_code", "Lines in today's source files that contain these exact words.", lambda words: clues.code(repo, words), words="exact text"),
        tool("find_clues", "What came with a line, what is like it, and what uses it.",
             lambda file, line: clues.report(repo, file, int(line))[0], **at),
    ]
    return {spec["function"]["name"]: (spec, run) for spec, run in found}


def answer(model: str, repo: Path, question: str) -> tuple[str, int]:
    """Let a chat model use the tools until it answers: its answer, and how many tools it called."""
    have, calls = tools(repo), 0
    messages = [{"role": "system", "content": why.INSTRUCTIONS}, {"role": "user", "content": finding.PROMPT.format(question=question)}]
    while True:
        body = {"model": model, "messages": messages, "stream": False, "options": {"num_ctx": CONTEXT, "temperature": 0, "seed": 0}}
        if calls < STEPS:
            body["tools"] = [spec for spec, _ in have.values()]
        reply = ollama("chat", body)["message"]
        messages.append(reply)
        wanted = reply.get("tool_calls") or []
        if not wanted or calls >= STEPS:
            return reply.get("content", ""), calls
        for call in wanted:
            calls += 1
            name, args = call["function"]["name"], call["function"].get("arguments") or {}
            try:
                text = have[name][1](**args)
            except why.WhyError as e:
                text = f"Error: {e}"
            except (KeyError, TypeError, ValueError):
                text = f"Error: there is no tool {name} with these arguments"
            messages.append({"role": "tool", "tool_name": name, "content": why.clip(text, 12_000)})
        if calls >= STEPS:
            messages.append({"role": "user", "content": "No more tools. Answer now, ending with the COMMITS line."})


def chat(model: str, first: int | None, saved: dict, save) -> dict:
    questions = [(n, q, right) for n in finding.SCORED for q, right in finding.cases(n)]
    vectors.MODEL = ""  # search as most people have it: with the built-in model
    vectors.download()
    done = saved.setdefault("answers", {})
    for i, (name, question, right) in enumerate(questions[:first], 1):
        key = f"{name}: {question}"
        if key in done:
            continue
        start = time.time()
        text, calls = answer(model, PROJECTS[name].repo, question)
        named, rank = finding.grade(PROJECTS[name].repo, text, right)
        done[key] = {"rank": rank, "named": named, "tools": calls, "seconds": round(time.time() - start)}
        save()
        print(f"{i}/{len(questions[:first])} {'right' if rank == 1 else 'wrong'} after {calls} tool calls, {done[key]['seconds']} s. {question[:80]}", flush=True)
    ranks = [a["rank"] for a in done.values()]
    return {"kind": "chat", "complete": len(done) == len(questions), "questions": len(done), "first right": ranks.count(1) / len(ranks),
            "right in 3": sum(r is not None for r in ranks) / len(ranks)}


def embedding(model: str, first: int | None, saved: dict, save) -> dict:
    vectors.MODEL = model
    done = saved.setdefault("answers", {})
    for name, project in list(PROJECTS.items())[:first]:
        if name in done:
            continue
        start = time.time()
        vectors.build(why.vector_cache(project.repo), why.to_embed(project.repo, why.git(project.repo, "rev-parse", "HEAD").strip()))
        done[name] = {w: retrieval.ranks_for(project, None, w)["words + meaning"] for w in retrieval.WORDING_KINDS}
        done[name]["seconds"] = round(time.time() - start)
        save()
    scores = {}
    for wording in retrieval.WORDING_KINDS:
        ranks = [r for found in done.values() for r in found[wording]]
        scores |= {f"{wording}, top {k}": sum(r is not None and r <= k for r in ranks) / len(ranks) for k in (1, 10)}
    return {"kind": "embedding", "complete": len(done) == len(PROJECTS), "questions": len(ranks), **scores}


def main(model: str, first: int | None) -> None:
    about = ollama("show", {"model": model}, 60)
    can = about.get("capabilities", [])
    if not {"embedding", "tools"} & set(can):
        raise why.WhyError(f"{model} can neither use tools nor make embeddings, so this test can't use it")
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / (re.sub(r"\W+", "-", model) + ".json")
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    saved |= {"model": model, "size": about.get("details", {}).get("parameter_size"), "quantization": about.get("details", {}).get("quantization_level")}
    with suppress(why.WhyError):  # a downloaded ZIP has no history
        saved["tool version"] = why.git(Path(__file__).resolve().parent, "rev-parse", "--short", "HEAD").strip()

    def save() -> None:
        partial = path.with_suffix(".tmp")
        partial.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        partial.replace(path)

    retrieval.clone(list(PROJECTS.values()))
    saved["scores"] = (embedding if "embedding" in can else chat)(model, first, saved, save)
    save()
    for name, value in saved["scores"].items():
        print(f"{name}: {value:.0%}" if isinstance(value, float) else f"{name}: {value}")
    print(f"\nSaved in {path}. To share it, attach the file to a new issue: {ISSUES}")


if __name__ == "__main__":
    try:
        match sys.argv[1:]:
            case [model] if not model.startswith("-"):
                main(model, None)
            case [model, "--first", n] if n.isdigit() and int(n):
                main(model, int(n))
            case _:
                sys.exit(__doc__)
    except why.WhyError as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit("\nStopped. Run the same command to go on.")

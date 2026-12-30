"""Does Claude find the right commit when it can use the whole tool? One search is only the start of that.

  python finding.py ask [name...]    ask the questions that have no saved answer yet (uses your Claude plan)
  python finding.py git [name...]    the same without this tool: Claude in the project folder, with git and all its files
  python finding.py score            show the results

Claude gets a question in everyday words from wordings/, this tool and nothing else, and names the commit. It can search several
times, open commits and trace lines. It can't read the changelog. Code checks the answer: right means that the commit mentions the
changelog entry's issue, or belongs to a pull request that does. That is stricter than the search test, where 10 guesses count.

Rules, fixed before the first scored question:
- The instructions were tried out on 16 questions from the projects used for tuning the search. Those results are not reported.
- The scored questions are 25 each from urllib3 and Sidekiq, picked at random with a fixed seed.
- Every question is scored, also when Claude gives up. A session that crashes is asked again.
"""
from __future__ import annotations

import json
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path

import answers
import eval as retrieval
import why

SAVED = {"tool": Path("answers") / "finding.json", "git": Path("answers") / "finding-git.json"}
SCORED = ["urllib3", "sidekiq"]
MODEL = "sonnet"
GIT = "Read,Grep,Glob," + ",".join(f"Bash(git {c}:*)" for c in ("log", "show", "blame", "grep", "diff"))
TOOLS = ["search_history", "show_commit", "why_line", "find_clues", "find_code"]
PROMPT = """You are helping a developer who doesn't know this codebase well. They ask:

{question}

Find the commit that made the change behind this question: the one that fixed, added or changed that behaviour. The code may already
contain the change, so the behaviour they describe can be from before it. Use the tools. When you are done, end with one line:

COMMITS: the commit id you think is right, then up to two others you considered likely, best first, separated by commas"""


def cases(name: str) -> list[tuple[str, set[str]]]:
    project = next(p for p in [retrieval.FLASK, *retrieval.ROUND_1, *retrieval.ROUND_4] if p.name == name)
    found = retrieval.questions(project, None, "everyday")
    return random.Random(0).sample(found, 25 if project in retrieval.ROUND_4 else 4)


def grade(repo: Path, text: str, right: set[str]) -> tuple[list[str], int | None]:
    """The commits an answer names, up to three, and the place of the first right one."""
    line = re.findall(r"COMMITS:(.*)", text)
    named = []
    for sha in re.findall(r"\b[0-9a-f]{7,40}\b", line[-1] if line else ""):
        with suppress(why.WhyError):  # an id that doesn't exist counts as wrong
            named.append(why.commit_id(repo, sha))
    return named[:3], next((i for i, sha in enumerate(named[:3], 1) if sha in right), None)


def ask(arm: str, names: list[str]) -> None:
    saved = json.loads(SAVED[arm].read_text(encoding="utf-8")) if SAVED[arm].exists() else {}
    todo = [(n, q, right) for n in names for q, right in cases(n) if f"{n}: {q}" not in saved]

    def one(job: tuple[str, str, set[str]]) -> None:
        name, question, right = job
        repo = Path(".eval").resolve() / name
        server = {"mcpServers": {"why": {"command": sys.executable, "args": [str(Path(why.__file__).resolve()), "mcp", str(repo)]}}}
        try:
            if arm == "git":
                reply = answers.call(PROMPT.format(question=question), MODEL, repo, "--allowedTools", GIT, tools="Bash,Read,Grep,Glob")
            else:  # in an empty folder, so that the only way to the project is the tool
                empty = Path(".eval/empty")
                empty.mkdir(exist_ok=True)
                reply = answers.call(PROMPT.format(question=question), MODEL, empty, "--mcp-config", json.dumps(server),
                                     "--allowedTools", ",".join(f"mcp__why__{t}" for t in TOOLS))
        except why.WhyError as e:
            print(f"{name}: asked again next time. {e}", flush=True)
            return
        named, rank = grade(repo, reply["result"], right)
        saved[f"{name}: {question}"] = {"rank": rank, "named": named, "right": sorted(right), "turns": reply.get("num_turns"), "answer": reply["result"]}
        SAVED[arm].write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(f"{name}: {'right' if rank == 1 else f'number {rank}' if rank else 'wrong'} after {reply.get('num_turns')} turns. {question[:90]}", flush=True)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, todo))


def score() -> None:
    print("| | Project | Questions | First commit named is right | Right one among up to 3 named | Turns |\n|---|---|---|---|---|---|")
    found = {arm: json.loads(path.read_text(encoding="utf-8")) for arm, path in SAVED.items() if path.exists()}
    for arm, saved in found.items():
        for name in [*SCORED, ""]:
            if rows := [v for k, v in saved.items() if k.startswith(tuple(SCORED)) and k.startswith(name)]:
                first, any_ = sum(r["rank"] == 1 for r in rows), sum(bool(r["rank"]) for r in rows)
                print(f"| {arm} | {name or 'Both'} | {len(rows)} | {first} ({first / len(rows):.0%}) | {any_} ({any_ / len(rows):.0%}) "
                      f"| {sum(r['turns'] for r in rows) / len(rows):.1f} |")
    if len(found) == 2:
        both = [(found["git"][k]["rank"] == 1, v["rank"] == 1) for k, v in found["tool"].items() if k in found["git"] and k.startswith(tuple(SCORED))]
        gained, lost = both.count((False, True)), both.count((True, False))
        print(f"\nFirst commit right: the tool gained {gained} and lost {lost}, sign test p = {retrieval.sign_test(gained, lost):.3g}")


if __name__ == "__main__":
    match sys.argv[1:]:
        case [("ask" | "git") as step, *names]:
            ask("tool" if step == "ask" else "git", names or SCORED)
        case ["score"]:
            score()
        case _:
            sys.exit(__doc__)

"""Measure retrieval on Flask. No chat model is involved, so the same commit and embeddings give the same numbers.

  git clone --single-branch https://github.com/pallets/flask .eval/flask
  git -C .eval/flask checkout 49943b5a
  python eval.py dev            tune against this half; exits with an error if quality drops below the floors
  python eval.py test           report this half
  python eval.py dev search     only the search part, to compare embedding models (set WHY_MODEL)
"""
from __future__ import annotations

import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import vectors
import why

REPO = Path(__file__).parent / ".eval" / "flask"
# Black runs, picked by hand from the log. The tool never sees this list.
FORMATTING = ["025589ee", "a5ff3cd0", "aa040c08"]
PER_GROUP = 80
# Regression floors for the dev half, set a little under the measured scores.
FLOORS = {"past Black": 0.95, "same as git": 0.65, "words top 10": 0.72}


def blame(file: str, *flags: str) -> list[str]:
    """The commit git blame gives for each line of a file."""
    out = why.git(REPO, "blame", "--porcelain", *flags, "HEAD", "--", file)
    return re.findall(r"^([0-9a-f]{40}) \d+ \d+", out, re.MULTILINE)


def line_cases(half: int) -> tuple[list, list, float]:
    """(file, line, expected commit) for lines blamed on a Black run, and for all other lines."""
    bad = {why.git(REPO, "rev-parse", s).strip() for s in FORMATTING}
    ignore = [f"--ignore-rev={s}" for s in bad]
    hidden, ordinary = [], []
    total = trapped = 0
    files = why.git(REPO, "ls-files", "*.py").splitlines()
    with ThreadPoolExecutor(4) as pool:
        plains, truths = list(pool.map(blame, files)), list(pool.map(lambda f: blame(f, *ignore), files))
    for file, plain_blame, true_blame in zip(files, plains, truths):
        text = (REPO / file).read_text(encoding="utf-8").splitlines()
        for n, (line, plain, truth) in enumerate(zip(text, plain_blame, true_blame), 1):
            if not re.search(r"\w", line):
                continue  # blank lines and lone brackets have no reason to find
            total += 1
            trapped += plain in bad
            if plain not in bad:
                ordinary.append((file, n, plain))
            elif truth not in bad:  # git itself could name an earlier commit
                hidden.append((file, n, truth))
    rng = random.Random(0)
    rng.shuffle(hidden)
    rng.shuffle(ordinary)
    return hidden[half::2][:PER_GROUP], ordinary[half::2][:PER_GROUP], trapped / total


def first_real_commit(case: tuple[str, int, str]) -> str:
    """The newest commit the tool doesn't flag as formatting, or "" if it flags them all."""
    file, line, _ = case
    return next((c.sha for c in why.why_line(REPO, file, line) if not c.cosmetic), "")


def pull_request(commit: why.Commit) -> set[str]:
    """A commit, plus the commits it merged if it is a pull request. Often only the merge names the issue."""
    found = {commit.sha}
    if commit.subject.startswith("Merge pull request"):
        merged = why.git(REPO, "rev-list", f"{commit.sha}^1..{commit.sha}^2").split()
        if len(merged) <= 20:  # bigger ones are long-lived branches, where most commits are about something else
            found.update(merged)
    return found


def search_cases(half: int) -> list[tuple[str, set[str]]]:
    """(changelog entry without its issue numbers, commits or pull requests that mention those numbers)."""
    commits = why.parse_log(why.git(REPO, "log", f"--format={why.FIELDS}"))
    by_id: dict[str, list[why.Commit]] = {}
    for c in commits:
        for number in re.findall(r"#(\d+)\b", f"{c.subject}\n{c.body}"):
            by_id.setdefault(number, []).append(c)
    cases = []
    for entry in re.split(r"^-   ", (REPO / "CHANGES.rst").read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]:
        entry = entry.split("\n\n")[0]
        ids = re.findall(r":(?:issue|pr):`(\d+)`", entry)
        answers = [c for i in ids for c in by_id.get(i, [])]
        if answers:
            cases.append((" ".join(re.sub(r":(?:issue|pr):`\d+`", "", entry).split()), answers))
    random.Random(0).shuffle(cases)
    with ThreadPoolExecutor(4) as pool:
        return [(query, set().union(*pool.map(pull_request, answers))) for query, answers in cases[half::2]]


def lines(half: int, verbose: bool) -> dict[str, float]:
    hidden, ordinary, share = line_cases(half)
    print(f"\nLines where git blame stops at a Black run: {share:.1%} of all Python lines")
    scores = {}
    with ThreadPoolExecutor(4) as pool:
        for name, cases in (("ordinary", ordinary), ("hidden by formatting", hidden)):
            found = list(pool.map(first_real_commit, cases))
            past = sum(bool(sha) and not sha.startswith(tuple(FORMATTING)) for sha in found) / len(cases)
            same = sum(sha == case[2] for sha, case in zip(found, cases)) / len(cases)
            print(f"  {name}, {len(cases)} lines: names a non-Black commit {past:.0%}, "
                  f"same commit as git blame told to ignore Black {same:.0%}")
            scores = {"past Black": past, "same as git": same}  # the hidden group comes last, so it is kept
            for case, sha in zip(cases, found):
                if verbose and sha != case[2]:
                    print("    differs", *case, "tool said", sha[:10])
    return scores


def searches(half: int) -> dict[str, float]:
    cases = search_cases(half)
    db = why.index(REPO, why.git(REPO, "rev-parse", "HEAD").strip())
    on_head = {sha for sha, in db.execute("SELECT sha FROM commits")}
    cache = why.vector_cache(REPO)
    ranks: dict[str, list[int | None]] = {"words": [], "meaning": [], "both": []}
    questions = [None] * len(cases)
    if cache.exists():
        questions = [q for i in range(0, len(cases), 32)
                     for q in vectors.embed([vectors.prefix(0) + query for query, _ in cases[i:i + 32]])]
    for (query, answers), question in zip(cases, questions):
        words = why.by_words(db, query, 50)
        meaning = [] if question is None else [
            sha for sha in vectors.nearest(cache, question, 50) if sha in on_head]
        for name, found in (("words", words), ("meaning", meaning), ("both", why.fuse(words, meaning))):
            ranks[name].append(next((i for i, sha in enumerate(found[:10], 1) if sha in answers), None))
    if not cache.exists():
        print(f"\nNo {vectors.MODEL} embeddings. Run `python why.py embed` inside {REPO} to include them.")
        ranks = {"words": ranks["words"]}

    print(f"\nSearch, {len(cases)} changelog entries, embeddings from {vectors.MODEL}")
    print("| Search by | Top 1 | Top 5 | Top 10 | MRR@10 |\n|---|---|---|---|---|")
    scores = {}
    for name, found in ranks.items():
        top = {k: sum(r is not None and r <= k for r in found) / len(found) for k in (1, 5, 10)}
        mrr = sum(1 / r for r in found if r) / len(found)
        print(f"| {name} | {top[1]:.0%} | {top[5]:.0%} | {top[10]:.0%} | {mrr:.2f} |")
        scores[f"{name} top 10"] = top[10]
    if "both" in ranks:
        pairs = list(zip(ranks["words"], ranks["both"]))
        print(f"Combined search gained {sum(a is None and b is not None for a, b in pairs)} top-10 hits "
              f"and lost {sum(a is not None and b is None for a, b in pairs)}, compared with words alone.")
    return scores


def main(split: str, *parts: str) -> None:
    half = {"dev": 0, "test": 1}[split]
    print(why.git(REPO, "version").strip())
    print(f"Flask {why.git(REPO, 'rev-parse', '--short', 'HEAD').strip()}, {split} half")
    scores = searches(half) | ({} if parts else lines(half, verbose=split == "dev"))
    low = [f"{name} is {scores[name]:.0%}, floor {floor:.0%}"
           for name, floor in FLOORS.items() if name in scores and scores[name] < floor]
    if split == "dev" and low:
        sys.exit("Quality dropped: " + "; ".join(low))


if __name__ == "__main__":
    args = sys.argv[1:]
    main(*args) if args[:1] in (["dev"], ["test"]) and args[1:] in ([], ["search"]) else sys.exit(__doc__)

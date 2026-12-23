"""Measure retrieval on Flask. No model involved, so the same commit always gives the same numbers.

  git clone --single-branch https://github.com/pallets/flask .eval/flask
  python eval.py dev     tune against this half
  python eval.py test    report this half
"""
from __future__ import annotations

import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import why

REPO = Path(__file__).parent / ".eval" / "flask"
# Black runs, picked by hand from the log. The tool never sees this list.
FORMATTING = ["025589ee", "a5ff3cd0", "aa040c08"]
PER_GROUP = 80


def blame(file: str, *flags: str) -> list[str]:
    """The commit git blame gives for each line of a file."""
    out = why.git(REPO, "blame", "--porcelain", *flags, "HEAD", "--", file)
    return re.findall(r"^([0-9a-f]{40}) \d+ \d+", out, re.M)


def line_cases(half: int) -> tuple[list, list, float]:
    """(file, line, expected commit) for lines blamed on a Black run, and for all other lines."""
    bad = {why.git(REPO, "rev-parse", s).strip() for s in FORMATTING}
    ignore = [f"--ignore-rev={s}" for s in bad]
    hidden, ordinary = [], []
    total = trapped = 0
    for file in why.git(REPO, "ls-files", "*.py").splitlines():
        text = (REPO / file).read_text(encoding="utf-8").splitlines()
        for n, (line, plain, truth) in enumerate(zip(text, blame(file), blame(file, *ignore)), 1):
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


def search_cases(half: int) -> list[tuple[str, set[str]]]:
    """(changelog entry without its issue numbers, commits that mention those numbers)."""
    commits = why.parse_log(why.git(REPO, "log", f"--format={why.FIELDS}"))
    by_id: dict[str, set[str]] = {}
    for c in commits:
        for number in re.findall(r"#(\d+)\b", f"{c.subject}\n{c.body}"):
            by_id.setdefault(number, set()).add(c.sha)
    cases = []
    for entry in re.split(r"^-   ", (REPO / "CHANGES.rst").read_text(encoding="utf-8"), flags=re.M)[1:]:
        entry = entry.split("\n\n")[0]
        ids = re.findall(r":(?:issue|pr):`(\d+)`", entry)
        answers = set().union(*(by_id.get(i, set()) for i in ids))
        if answers:
            cases.append((" ".join(re.sub(r":(?:issue|pr):`\d+`", "", entry).split()), answers))
    random.Random(0).shuffle(cases)
    return cases[half::2]


def rank(case: tuple[str, set[str]]) -> int | None:
    query, answers = case
    return next((i for i, c in enumerate(why.search(REPO, query), 1) if c.sha in answers), None)


def main(split: str) -> None:
    half = {"dev": 0, "test": 1}[split]
    print(f"Flask {why.git(REPO, 'rev-parse', '--short', 'HEAD').strip()}, {split} half")

    hidden, ordinary, share = line_cases(half)
    print(f"\nLines where git blame stops at a Black run: {share:.1%} of all Python lines")
    with ThreadPoolExecutor(4) as pool:
        for name, cases in (("hidden by formatting", hidden), ("ordinary", ordinary)):
            found = list(pool.map(first_real_commit, cases))
            past = sum(bool(sha) and not sha.startswith(tuple(FORMATTING)) for sha in found)
            same = sum(sha == case[2] for sha, case in zip(found, cases))
            print(f"  {name}, {len(cases)} lines: names a non-Black commit {past / len(cases):.0%}, "
                  f"same commit as git blame told to ignore Black {same / len(cases):.0%}")
            if split == "dev":
                for case, sha in zip(cases, found):
                    if sha != case[2]:
                        print("    differs", *case, "tool said", sha[:10])

    cases = search_cases(half)
    ranks = [rank(c) for c in cases]
    print(f"\nSearch, {len(cases)} changelog entries")
    for k in (1, 5, 10):
        print(f"  right commit in top {k}: {sum(r is not None and r <= k for r in ranks) / len(ranks):.0%}")
    print(f"  MRR@10: {sum(1 / r for r in ranks if r) / len(ranks):.2f}")
    if split == "dev":
        for (query, _), r in zip(cases, ranks):
            if r is None:
                print("    miss", query[:150])


if __name__ == "__main__":
    main(sys.argv[1] if sys.argv[1:] in (["dev"], ["test"]) else sys.exit(__doc__))

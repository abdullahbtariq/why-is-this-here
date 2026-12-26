"""Measure retrieval. No chat model is involved, so the same commits and embeddings give the same numbers.

  python eval.py clone [name...]  get projects at the commits used here
  python eval.py embed [name...]  embed their commit messages (needs Ollama)
  python eval.py dev              tune against this half of Flask; exits with an error below the quality floors
  python eval.py test             report the other half of Flask
  python eval.py dev search       only the search part, to compare embedding models (set WHY_MODEL)
  python eval.py tune             compare fusion weights on the projects used for tuning
  python eval.py new [name...]    score projects the tool was never tuned on
  python eval.py lines [name...]  only the line tracing part, on the projects of round 3

Rules for new projects, fixed before any of them was scored:
- Python projects whose repo has a changelog that links to issues and a .git-blame-ignore-revs file. Of the 20 well-known
  ones checked, those with the shortest histories and at least 50 usable changelog entries. None shares Flask's team.
- The formatting commits are each project's own list, in full, even where a commit did more than formatting.
- Every project is reported, and each round is scored once.

Round 1 was requests, coveragepy and scrapy, scored at commit 96034be. They were then used to tune the code search.
Round 2 is aiohttp, pip and pytest. Its main result is top 10, messages and code against messages alone, over all three.
Round 3 only tests line tracing, after the tool learned to recognise automated clean-ups from rounds 1 and 2. It is the three
projects with the shortest histories of those that list at least 5 clean-ups, out of 35 more well-known Python projects.
"""
from __future__ import annotations

import random
import re
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from math import comb
from pathlib import Path

import vectors
import why

ROOT = Path(__file__).parent / ".eval"
REPO = ROOT / "flask"


@dataclass(frozen=True)
class Project:
    name: str
    url: str
    commit: str
    changelog: str
    refs: str  # how the changelog writes issue numbers
    later_refs: bool = False  # the numbers come in a paragraph of their own, after the entry
    bullet: str = r"^ *[-*] +(?=\S)"
    formatting: tuple[str, ...] = ()  # empty means: use the project's own .git-blame-ignore-revs

    @property
    def repo(self) -> Path:
        return ROOT / self.name

    def formatting_commits(self) -> set[str]:
        if self.formatting:
            return {why.git(self.repo, "rev-parse", s).strip() for s in self.formatting}
        listed = why.git(self.repo, "show", "HEAD:.git-blame-ignore-revs")
        history = set(why.git(self.repo, "rev-list", "HEAD").split())  # some lists name commits that were rewritten
        return set(re.findall(r"^[0-9a-f]{40}", listed, re.MULTILINE)) & history


# Flask has no such list, so its Black runs were picked by hand from the log. The tool never sees any of these lists.
FLASK = Project("flask", "https://github.com/pallets/flask", "49943b5a", "CHANGES.rst", r":(?:issue|pr):`(\d+)`",
                False, r"^-   ", ("025589ee", "a5ff3cd0", "aa040c08"))
ROUND_1 = [
    Project("requests", "https://github.com/psf/requests", "76dfda3dbb", "HISTORY.md", r"#(\d+)\b"),
    Project("coveragepy", "https://github.com/nedbat/coveragepy", "b2f9643eb3", "CHANGES.rst", r"`(?:issue|pull) (\d+)`_"),
    Project("scrapy", "https://github.com/scrapy/scrapy", "5a327c2107", "docs/news.rst", r":gh:`(\d+)`"),
]
ROUND_2 = [
    Project("aiohttp", "https://github.com/aio-libs/aiohttp", "74895a473e", "CHANGES.rst", r":(?:issue|pr):`(\d+)`", True),
    Project("pip", "https://github.com/pypa/pip", "4a58567566", "NEWS.rst", r"`#(\d+) <[^>]*>`_"),
    Project("pytest", "https://github.com/pytest-dev/pytest", "efd04fef10", "doc/en/changelog.rst", r"`#(\d+) <[^>]*>`_"),
]
ROUND_3 = [
    Project("networkx", "https://github.com/networkx/networkx", "b8ddbea92f", "", ""),
    Project("dask", "https://github.com/dask/dask", "b1e40047e4", "", ""),
    Project("mypy", "https://github.com/python/mypy", "cf6a17086c", "", ""),
]
PER_GROUP = 80
MAX_ENTRIES = 200  # per project, so that the one with the longest changelog doesn't decide the result
# Regression floors for the dev half, set a little under the measured scores.
FLOORS = {"past formatting": 0.95, "same as git": 0.65, "messages + code top 10": 0.80}


def blame(repo: Path, file: str, *flags: str) -> list[str]:
    """The commit git blame gives for each line of a file."""
    out = why.git(repo, *why.BLAME, *flags, "HEAD", "--", file)
    return re.findall(r"^([0-9a-f]{40}) \d+ \d+", out, re.MULTILINE)


def line_cases(project: Project, half: int | None) -> tuple[list, list, float]:
    """(file, line, expected commit) for lines blamed on a formatting commit, and for all other lines."""
    repo, bad = project.repo, project.formatting_commits()
    ignore = [f"--ignore-rev={s}" for s in bad]
    hidden, ordinary = [], []
    total = trapped = 0
    files = [f for f in why.git(repo, "ls-files", "*.py").splitlines() if not (repo / f).is_symlink()]
    with ThreadPoolExecutor(4) as pool:
        plains, truths = list(pool.map(lambda f: blame(repo, f), files)), list(
            pool.map(lambda f: blame(repo, f, *ignore), files))
    for file, plain_blame, true_blame in zip(files, plains, truths):
        text = (repo / file).read_text(encoding="utf-8", errors="replace").split("\n")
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
    part = slice(None) if half is None else slice(half, None, 2)
    return hidden[part][:PER_GROUP], ordinary[part][:PER_GROUP], trapped / total


def first_real_commit(repo: Path, case: tuple[str, int, str]) -> str:
    """The newest commit the tool doesn't flag as formatting, or "" if it flags them all."""
    file, line, _ = case
    return next((c.sha for c in why.why_line(repo, file, line) if not c.cosmetic), "")


def pull_request(repo: Path, commit: why.Commit) -> set[str]:
    """A commit, plus the commits it merged if it is a pull request. Often only the merge names the issue."""
    found = {commit.sha}
    if commit.subject.startswith("Merge pull request"):
        merged = why.git(repo, "rev-list", f"{commit.sha}^1..{commit.sha}").split()  # includes the merge itself
        if len(merged) <= 21:  # bigger ones are long-lived branches, where most commits are about something else
            found.update(merged)
    return found


def search_cases(project: Project, half: int | None) -> list[tuple[str, set[str]]]:
    """(changelog entry without its issue numbers, commits or pull requests that mention those numbers)."""
    commits = why.parse_log(why.git(project.repo, "log", f"--format={why.FIELDS}"))
    by_id: dict[str, list[why.Commit]] = {}
    for c in commits:
        for number in re.findall(r"#(\d+)\b", f"{c.subject}\n{c.body}"):
            by_id.setdefault(number, []).append(c)
    cases = []
    log = (project.repo / project.changelog).read_text(encoding="utf-8")
    for entry in re.split(project.bullet, log, flags=re.MULTILINE)[1:]:
        whole, entry = entry, entry.split("\n\n")[0]
        numbers = re.findall(project.refs, whole if project.later_refs else entry)
        answers = [c for i in numbers for c in by_id.get(i, [])]
        if answers:
            query = re.sub(r"https?://\S+/(?:issues|pull)/\d+", "", re.sub(project.refs, "", entry))  # links repeat the number
            cases.append((" ".join(query.split()), answers))
    random.Random(0).shuffle(cases)
    with ThreadPoolExecutor(4) as pool:
        return [(query, set().union(*pool.map(lambda c: pull_request(project.repo, c), answers)))
                for query, answers in (cases[:MAX_ENTRIES] if half is None else cases[half::2])]


def lines(project: Project, half: int | None, verbose: bool = False) -> dict[str, float]:
    why.listed_clean_ups = lambda repo: frozenset()  # the tool may use this list, but here it is the answer key
    hidden, ordinary, share = line_cases(project, half)
    bad = project.formatting_commits()
    print(f"\nLines where git blame stops at a formatting commit: {share:.1%} of all Python lines")
    scores = {}
    with ThreadPoolExecutor(4) as pool:
        for name, cases in (("ordinary", ordinary), ("hidden by formatting", hidden)):
            found = list(pool.map(lambda case: first_real_commit(project.repo, case), cases))
            past = sum(bool(sha) and sha not in bad for sha in found) / len(cases)
            same = sum(sha == case[2] for sha, case in zip(found, cases)) / len(cases)
            print(f"  {name}, {len(cases)} lines: names a non-formatting commit {past:.0%}, "
                  f"same commit as git blame told to ignore those {same:.0%}")
            scores = {"past formatting": past, "same as git": same}  # the hidden group comes last, so it is kept
            for case, sha in zip(cases, found):
                if verbose and sha != case[2]:
                    print("    differs", *case, "tool said", sha[:10])
    return scores


def rankings(project: Project, half: int | None) -> Iterator[tuple[set[str], dict[str, list[str]]]]:
    """For each changelog entry: the right commits, and what each kind of search found."""
    repo, cases = project.repo, search_cases(project, half)
    head = why.git(repo, "rev-parse", "HEAD").strip()
    db, messages_only = why.index(repo, head), why.index(repo, head, with_code=False)
    wiped = sqlite3.connect(":memory:")  # the same project, if nobody had written a single useful commit message
    db.backup(wiped)
    wiped.execute("UPDATE commits SET subject = '', body = ''")
    on_head = {sha for sha, in db.execute("SELECT sha FROM commits")}
    cache = why.vector_cache(repo)
    if not cache.exists():
        print(f"\nNo {vectors.MODEL} embeddings for {project.name}. Run `python eval.py embed {project.name}`.")
    for start in range(0, len(cases), 32):
        batch = cases[start:start + 32]
        questions = vectors.embed([vectors.prefix(0) + q for q, _ in batch]) if cache.exists() else [None] * len(batch)
        for (query, answers), question in zip(batch, questions):
            found = {"messages": why.by_words(messages_only, query, 50, title_weight=1),
                     "messages + code": why.by_words(db, query, 50),
                     "code, messages wiped": why.by_words(wiped, query, 50)}
            if question is not None:
                found["meaning"] = [sha for sha in vectors.nearest(cache, question, 50) if sha in on_head]
            yield answers, found


def first_hit(found: list[str], answers: set[str]) -> int | None:
    return next((i for i, sha in enumerate(found[:20], 1) if sha in answers), None)


def ranks_for(project: Project, half: int | None) -> dict[str, list[int | None]]:
    """Where the first right commit came for each changelog entry, or None if it missed the top 20."""
    ranks: dict[str, list[int | None]] = {}
    for answers, found in rankings(project, half):
        if "meaning" in found:
            found["messages + meaning"] = why.fuse(found["messages"], found["meaning"], 1)  # the search before code
            found["all three"] = why.fuse(found["messages + code"], found["meaning"])
        for name, shas in found.items():
            ranks.setdefault(name, []).append(first_hit(shas, answers))
    return ranks


def tune() -> None:
    weights = (0, 0.25, 0.5, 0.75, 1)
    print("| Top 1 / top 10 by weight of meaning | " + " | ".join(map(str, weights)) + " |\n" + "|---" * 6 + "|")
    for project in [FLASK, *ROUND_1]:
        cases = list(rankings(project, 0 if project is FLASK else None))
        cells = []
        for w in weights:
            hits = [first_hit(why.fuse(f["messages + code"], f["meaning"], w), answers) for answers, f in cases]
            cells.append(f"{sum(h == 1 for h in hits) / len(hits):.1%} / {sum(bool(h) and h <= 10 for h in hits) / len(hits):.1%}")
        print(f"| {project.name} | " + " | ".join(cells) + " |", flush=True)


def searches(ranks: dict[str, list[int | None]]) -> dict[str, float]:
    print(f"\nSearch, {len(ranks['messages'])} changelog entries, embeddings from {vectors.MODEL}")
    print("| Search by | Top 1 | Top 5 | Top 10 | Top 20 | MRR@10 |\n|---|---|---|---|---|---|")
    scores = {}
    for name, found in ranks.items():
        top = {k: sum(r is not None and r <= k for r in found) / len(found) for k in (1, 5, 10, 20)}
        mrr = sum(1 / r for r in found if r and r <= 10) / len(found)
        print(f"| {name} | {top[1]:.0%} | {top[5]:.0%} | {top[10]:.0%} | {top[20]:.0%} | {mrr:.2f} |")
        scores[f"{name} top 10"] = top[10]
    for before, after in (("messages", "messages + code"), ("messages + meaning", "all three"),
                          ("messages + code", "all three")):
        if before in ranks and after in ranks:
            compare(before, after, ranks)
    return scores


def compare(before: str, after: str, ranks: dict[str, list[int | None]]) -> None:
    pairs = list(zip(ranks[before], ranks[after]))
    change = [((b or 99) <= 10) - ((a or 99) <= 10) for a, b in pairs]
    gained, lost = change.count(1), change.count(-1)
    rng = random.Random(0)
    draws = sorted(sum(rng.choices(change, k=len(change))) / len(change) for _ in range(4000))
    print(f"{before} -> {after}: gained {gained} top-10 hits, lost {lost}, {(gained - lost) / len(pairs):+.1%} "
          f"(95% range {draws[100]:+.1%} to {draws[-101]:+.1%}, sign test p = {sign_test(gained, lost):.3g})")


def sign_test(gained: int, lost: int) -> float:
    """Two-sided chance of a split at least this uneven if gains and losses were equally likely."""
    n = gained + lost
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(gained, lost) + 1)) / 2 ** n)


def flask(split: str, *parts: str) -> None:
    half = {"dev": 0, "test": 1}[split]
    print(f"{why.git(REPO, 'version').strip()}\nFlask {FLASK.commit}, {split} half")
    scores = searches(ranks_for(FLASK, half)) | ({} if parts else lines(FLASK, half, verbose=split == "dev"))
    low = [f"{name} is {scores[name]:.0%}, floor {floor:.0%}"
           for name, floor in FLOORS.items() if name in scores and scores[name] < floor]
    if split == "dev" and low:
        sys.exit("Quality dropped: " + "; ".join(low))


def new(projects: list[Project]) -> None:
    together: dict[str, list[int | None]] = {}
    for project in projects:
        print(f"\n## {project.name} at {project.commit}")
        ranks = ranks_for(project, None)
        searches(ranks)
        lines(project, None)
        for name, found in ranks.items():
            together.setdefault(name, []).extend(found)
    print("\n## All of these projects together")
    searches(together)


def only_lines(projects: list[Project]) -> None:
    for project in projects:
        print(f"\n## {project.name} at {project.commit}")
        lines(project, None)


def clone(projects: list[Project]) -> None:
    for p in projects:
        if not p.repo.exists():
            subprocess.run(["git", "clone", "-q", "--single-branch", p.url, str(p.repo)], check=True)
        subprocess.run(["git", "-C", str(p.repo), "checkout", "-q", p.commit], check=True)


def embed(projects: list[Project]) -> None:
    for p in projects:
        print(p.name, flush=True)
        vectors.build(why.vector_cache(p.repo), why.parse_log(why.git(p.repo, "log", f"--format={why.FIELDS}")))


def main(argv: list[str]) -> None:
    known = {p.name: p for p in [FLASK, *ROUND_1, *ROUND_2, *ROUND_3]}
    match argv:
        case ["dev" | "test"] | ["dev" | "test", "search"]:
            flask(*argv)
        case ["tune"]:
            tune()
        case [("clone" | "embed" | "new" | "lines") as step, *names] if set(names) <= set(known):
            default = {"new": ROUND_2, "lines": ROUND_3}.get(step, list(known.values()))
            {"clone": clone, "embed": embed, "new": new, "lines": only_lines}[step]([known[n] for n in names] or default)
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])

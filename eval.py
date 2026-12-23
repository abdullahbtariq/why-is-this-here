"""Measure retrieval. No chat model is involved, so the same commits and embeddings give the same numbers.

  python eval.py clone [name...]  get the projects at the commits used here (about 100 MB for all four)
  python eval.py embed [name...]  embed their commit messages (needs Ollama)
  python eval.py dev              tune against this half of Flask; exits with an error below the quality floors
  python eval.py test             report the other half of Flask
  python eval.py dev search       only the search part, to compare embedding models (set WHY_MODEL)
  python eval.py new [name...]    projects the tool was never tuned on

Rules for the new projects, fixed before any of them was scored:
- Python projects whose repo has a changelog that links to issues and a .git-blame-ignore-revs file. Of the 20 well-known
  ones checked, the 3 with the shortest histories and at least 50 usable changelog entries. None shares Flask's team.
- Nothing in the tool changes: same model, same fusion, same formatting check.
- The main result is top 10, combined search against words alone, over all three together. Every project is reported.
- The formatting commits are each project's own list, in full, even where a commit did more than formatting.
"""
from __future__ import annotations

import random
import re
import subprocess
import sys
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
                r"^-   ", ("025589ee", "a5ff3cd0", "aa040c08"))
NEW = [
    Project("requests", "https://github.com/psf/requests", "76dfda3dbb", "HISTORY.md", r"#(\d+)\b"),
    Project("coveragepy", "https://github.com/nedbat/coveragepy", "b2f9643eb3", "CHANGES.rst", r"`(?:issue|pull) (\d+)`_"),
    Project("scrapy", "https://github.com/scrapy/scrapy", "5a327c2107", "docs/news.rst", r":gh:`(\d+)`"),
]
PER_GROUP = 80
MAX_ENTRIES = 200  # per project, so that the one with the longest changelog doesn't decide the result
# Regression floors for the dev half, set a little under the measured scores.
FLOORS = {"past formatting": 0.95, "same as git": 0.65, "words top 10": 0.72}


def blame(repo: Path, file: str, *flags: str) -> list[str]:
    """The commit git blame gives for each line of a file."""
    out = why.git(repo, "blame", "--porcelain", *flags, "HEAD", "--", file)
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
        entry = entry.split("\n\n")[0]
        answers = [c for i in re.findall(project.refs, entry) for c in by_id.get(i, [])]
        if answers:
            query = re.sub(r"https?://\S+/(?:issues|pull)/\d+", "", re.sub(project.refs, "", entry))  # links repeat the number
            cases.append((" ".join(query.split()), answers))
    random.Random(0).shuffle(cases)
    with ThreadPoolExecutor(4) as pool:
        return [(query, set().union(*pool.map(lambda c: pull_request(project.repo, c), answers)))
                for query, answers in (cases[:MAX_ENTRIES] if half is None else cases[half::2])]


def lines(project: Project, half: int | None, verbose: bool = False) -> dict[str, float]:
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


def ranks_for(project: Project, half: int | None) -> dict[str, list[int | None]]:
    """Where the first right commit came for each changelog entry, or None if it missed the top 10."""
    repo, cases = project.repo, search_cases(project, half)
    db = why.index(repo, why.git(repo, "rev-parse", "HEAD").strip())
    on_head = {sha for sha, in db.execute("SELECT sha FROM commits")}
    cache = why.vector_cache(repo)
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
        print(f"\nNo {vectors.MODEL} embeddings for {project.name}. Run `python eval.py embed {project.name}`.")
        ranks = {"words": ranks["words"]}
    return ranks


def searches(ranks: dict[str, list[int | None]]) -> dict[str, float]:
    print(f"\nSearch, {len(ranks['words'])} changelog entries, embeddings from {vectors.MODEL}")
    print("| Search by | Top 1 | Top 5 | Top 10 | MRR@10 |\n|---|---|---|---|---|")
    scores = {}
    for name, found in ranks.items():
        top = {k: sum(r is not None and r <= k for r in found) / len(found) for k in (1, 5, 10)}
        mrr = sum(1 / r for r in found if r) / len(found)
        print(f"| {name} | {top[1]:.0%} | {top[5]:.0%} | {top[10]:.0%} | {mrr:.2f} |")
        scores[f"{name} top 10"] = top[10]
    if "both" in ranks:
        pairs = list(zip(ranks["words"], ranks["both"]))
        gained = sum(a is None and b is not None for a, b in pairs)
        lost = sum(a is not None and b is None for a, b in pairs)
        rng = random.Random(0)
        change = [(b is not None) - (a is not None) for a, b in pairs]
        draws = sorted(sum(rng.choices(change, k=len(change))) / len(change) for _ in range(4000))
        print(f"Combined search gained {gained} top-10 hits and lost {lost}, compared with words alone: "
              f"{(gained - lost) / len(pairs):+.1%} (95% range {draws[100]:+.1%} to {draws[-101]:+.1%}, "
              f"sign test p = {sign_test(gained, lost):.3f})")
    return scores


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
    known = {p.name: p for p in [FLASK, *NEW]}
    match argv:
        case ["dev" | "test"] | ["dev" | "test", "search"]:
            flask(*argv)
        case [("clone" | "embed" | "new") as step, *names] if set(names) <= set(known):
            chosen = [known[n] for n in names] or (NEW if step == "new" else list(known.values()))
            {"clone": clone, "embed": embed, "new": new}[step](chosen)
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])

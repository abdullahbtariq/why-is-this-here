"""Speak up when an edit is about to remove code that was added for a recorded reason.

`hook` is called by Claude Code before each edit. If the edit deletes lines that came from a fix, or only deletes and the lines came
with their own tests, the edit is held back once and Claude is told what the lines were for. If history gives no such reason, an edit that
only deletes is held once too when the function or class around the lines is still in use, and Claude is shown where. Making the same edit
again goes through: the point is that nobody removes them unknowingly. Further deletions in that file, and changed definitions, are shown with
their uses but not held.
If a fix is only rewritten, or the deleted lines came from a commit that explains itself without being a fix, Claude is told but
not held back. Rewriting anything else is ordinary work and passes in silence.
`check` does the same for a whole diff, so it also works before a commit, in CI, and without any AI.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path
from threading import Thread
from typing import NamedTuple

import why

# Words that say a commit repaired or protected something. A guess from the message, so the message is always shown.
FIX = re.compile(r"\b(fix(e[sd])?|bugs?|bugfix|hotfix|regress\w*|secur\w*|vulnerab\w*|cve-\d+\S*|crash\w*|race|races|leak\w*|deadlock\w*"
                 r"|hangs?|infinite|corrupt\w*|workaround|work around|prevent\w*|broken?|breaks|incorrect\w*|wrong\w*)\b", re.IGNORECASE)
# Fixes of these are about the text, not about what the code does.
TRIVIAL = re.compile(r"\b(typos?|spelling|grammar|wording|docs?|docstrings?|documentation|lint\w*|flake8|mypy|typing|type (hint\w*|annotat\w*)"
                     r"|whitespace|indent\w*|pep ?-?8|changelog|formatting|style|tests?|testsuite|refactor\w*|rename\w*|merge|fixup)\b", re.IGNORECASE)
COMMENT = re.compile(r"\s*(#(?!include|if|define|pragma)|//|/?\*)")
TEST_FILE = re.compile(r"(^|/)(tests?|testing|specs?|__tests__)/|(^|/)test_|[_.](test|spec)\.\w+$", re.IGNORECASE)
TEST_START = re.compile(r"\s*((async )?def test|func Test|(it|test|describe)\b|fn \w*test|#\[test\])")
COMMITS = re.compile(r"\bgit\b[^|;&\n]*\scommit\b")
CLOSES = re.compile(r"\b(fix(e[sd])?|close[sd]?|resolve[sd]?):? (issue )?#\d+", re.IGNORECASE)
FOCUSED = 6  # files. In a bigger commit, most lines have nothing to do with the fix
SMALL = 15  # the same limit for a commit that came with tests: it does one thing, and its tests say what
PATIENCE = 15  # seconds. Claude Code would stop waiting after 20, without telling anyone
LONGEST = 8000  # characters. Claude Code cuts a message at 10,000, and the advice comes last
MAX_COMMITS = 4  # looked up and shown per edit: a big rewrite needs a hint, not a history book
# Words that explain. Only believed in the body of a message, because a title is too short to give a reason.
REASON = re.compile(r"\b(because|so that|in order to|otherwise|to avoid|to prevent|instead of|must|needs? to|to ensure|make sure|allows?|since)\b",
                    re.IGNORECASE)
CODE = {glob[1:] for glob in why.CODE_FILES}


def lost_lines(old: str, new: str) -> dict[int, bool]:
    """The lines of code in `old` whose content is gone from `new`, and whether they were deleted (True) or rewritten (False).

    Moved, reformatted and extended lines aren't lost.
    """
    before, after = old.splitlines(), new.splitlines()
    fewer = Counter(line.strip() for line in before) - Counter(line.strip() for line in after)  # a moved line is still there
    lost = {}
    for op, a, b, c, d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op not in ("delete", "replace"):
            continue
        added = Counter(why.tokens("\n".join("+" + line for line in after[c:d]), "+"))
        for n in range(a, b):
            words = Counter(why.tokens("-" + before[n], "-"))
            if len(re.findall(r"\w", before[n])) >= 4 and not COMMENT.match(before[n]) and fewer[before[n].strip()] and words - added:
                lost[n + 1] = d - c < (b - a) / 2
    return lost


def that_matter(file: str, text: str, lines: dict[int, bool]) -> dict[int, bool]:
    """In test files, only the start of a test counts: taking away a whole regression test, not editing one."""
    if not TEST_FILE.search(file):
        return lines
    code = text.splitlines()
    return {n: deleted for n, deleted in lines.items() if TEST_START.match(code[n - 1])}


def weight(repo: Path, c: why.Commit) -> int:
    """2 for a focused fix, 1 for a commit that explains itself or closes an issue, 0 for one that gives no reason."""
    body = re.sub(r"^[\w-]+: .*$", "", c.body, flags=re.MULTILINE)  # trailers such as "Signed-off-by: ..."
    if TRIVIAL.search(c.subject):
        return 0
    if FIX.search(c.subject) and len(why.changed_files(repo, c.sha)) <= FOCUSED:
        return 2
    return int(bool(CLOSES.search(body) or len(body) >= 40 and (REASON.search(body) or FIX.search(body))))


def only_deletes(old: str, new: str) -> bool:
    """Whether a change adds no code. Ordinary edits rarely do that, "please remove this" always does."""
    before, after = (Counter(line.strip() for line in text.splitlines() if line.strip()) for text in (old, new))
    return all(COMMENT.match(line) or line in ("pass", "...") for line in after - before)  # "# removed" is still a deletion


def its_tests(repo: Path, c: why.Commit) -> list[str]:
    """The test files that a small commit brought along. Tests are how a project says that something has to keep working."""
    files = why.changed_files(repo, c.sha)
    return [] if TRIVIAL.search(c.subject) or len(files) > SMALL else [f for f in files if TEST_FILE.search(f)]


def reasons(repo: Path, file: str, lines: dict[int, bool], rev: str = "", pure: bool = False) -> list[tuple[int, why.Commit, list[int]]]:
    """The commits with a reason that these lines came from, looking past clean-ups and moves: (weight, commit, lines).

    `pure` says that the edit only deletes. Then code that came with tests counts as much as a fix.
    """
    if not lines:
        return []
    spans = [flag for n in list(lines)[:400] for flag in ("-L", f"{n},{n}")]
    blamed = re.findall(r"^([0-9a-f]{40}) \d+ (\d+)", why.git(repo, *why.BLAME, *spans, *([rev] if rev else []), "--", file), re.MULTILINE)
    groups: dict[str, list[int]] = {}
    for sha, n in blamed:
        if set(sha) != {"0"}:  # those lines aren't committed yet
            groups.setdefault(sha, []).append(int(n))
    biggest = sorted(groups.values(), key=len, reverse=True)[:MAX_COMMITS * 2]

    def origin(numbers: list[int]) -> why.Commit | None:
        return next((c for c in why.why_line(repo, file, numbers[0], 4, rev)
                     if not c.cosmetic and (not c.moved_from or FIX.search(c.subject))), None)  # a fix can move code too

    found: dict[str, tuple[int, why.Commit, list[int]]] = {}
    with ThreadPoolExecutor(4) as pool:
        for commit, numbers in zip(pool.map(origin, biggest), biggest):
            tested = pure and not TEST_FILE.search(file) and commit and its_tests(repo, commit)
            if commit and (strength := 2 if tested else weight(repo, commit)):
                strength -= not (pure or any(lines[n] for n in numbers))
                before = found.get(commit.sha, (0, commit, []))
                found[commit.sha] = (max(strength, before[0]), commit, before[2] + numbers)
    return sorted((x for x in found.values() if x[0]), key=lambda x: (-x[0], -len(x[2])))[:MAX_COMMITS]


def describe(repo: Path, file: str, found: list[tuple[int, why.Commit, list[int]]]) -> str:
    parts = []
    for _, c, lines in found:
        first, last = min(lines), max(lines)
        where = f"line {first}" if first == last else f"{len(lines)} of the lines {first} to {last}"
        parts.append(f"{file}, {where}, from commit {c.sha[:10]} ({c.date}, {c.author}):\n{c.subject}\n{why.clip(c.body, 600)}".strip()
                     + (f"\nTests that came with it: {', '.join(tests[:3])}" if (tests := its_tests(repo, c)) else ""))
    return "\n\n".join(parts)


def after_edit(text: str, tool: str, args: dict) -> str | None:
    """What a file will contain after one of Claude Code's edits, or None if the edit can't apply."""
    if tool == "Write":
        return args["content"].replace("\r\n", "\n")
    old, new = (args[k].replace("\r\n", "\n") for k in ("old_string", "new_string"))
    if not old or old not in text:
        return None
    return text.replace(old, new, -1 if args.get("replace_all") else 1)


def seen_before(session: str) -> Path:
    """Where the commits already shown in this session are kept, so that each one is told once and holds once at most."""
    return Path(tempfile.gettempdir()) / f"why-{hashlib.sha256(session.encode()).hexdigest()[:20]}.json"


def removed(tool: str, args: dict) -> tuple[Path, str, str, str] | None:
    """What an edit changes: the repo, the file, and its text before and after."""
    path = Path(args["file_path"]).resolve()
    if tool not in ("Edit", "Write") or path.suffix not in CODE or not path.is_file():
        return None
    text = path.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n")
    new = after_edit(text, tool, args)
    if new is None or not lost_lines(text, new):
        return None
    repo = why.repo_root(path.parent)
    return repo, path.relative_to(repo.resolve()).as_posix(), text, new


def still_used(repo: Path, file: str, text: str, lost: dict[int, bool], rev: str, pure: bool) -> tuple[str, str] | None:
    """The function, class or setting that is deleted, or that the deleted lines are in, and where it is used.

    None if it isn't used, or if the lines are new. In a rewrite, only a changed definition counts, because that is what its users rely on.
    """
    import clues  # which needs this module too
    code = text.split("\n")
    line = next((n for n in sorted(lost) if clues.DEFINES.match(code[n - 1])), min(lost) if pure else 0)
    if not line or TEST_FILE.search(file) or not (name := clues.enclosing(code, line)):
        return None
    used_by, tested_by = clues.uses(repo, file, name)
    if not used_by + tested_by or why.git(repo, *why.BLAME, "-L", f"{line},{line}", *([rev] if rev else []), "--", file).startswith("0" * 40):
        return None
    return name, "\n".join([f"{file}, line {line}, in `{name}`"] + [f"{title}:\n{clues.listed(found)}" for title, found in (
        ("Used here", used_by), ("Tests that mention it", tested_by)) if found])


class Loss(NamedTuple):
    """What is known about the code that one file loses."""
    file: str
    found: list[tuple[int, why.Commit, list[int]]]  # its reasons
    used: tuple[str, str] | None  # the name and the places
    pure: bool  # only deleted, not rewritten


def examine(repo: Path, file: str, old: str, new: str, rev: str = "") -> Loss | None:
    if not (lost := lost_lines(old, new)):
        return None
    pure = only_deletes(old, new)
    loss = Loss(file, reasons(repo, file, that_matter(file, old, lost), rev, pure), still_used(repo, file, old, lost, rev, pure), pure)
    return loss if loss.found or loss.used else None


def hook(event: dict) -> dict | None:
    """The answer to a PreToolUse event of Claude Code. None lets the edit through without a word."""
    tool, args, folder = event["tool_name"], event["tool_input"], event.get("cwd", ".")
    if tool in ("Bash", "PowerShell"):
        # Files can also be changed from the shell. That can't be foreseen, so it is caught when the change is committed.
        if not COMMITS.search(args["command"]):
            return None
        repo = why.repo_root(Path(folder))
        losses = check(repo, "HEAD")
    else:
        if not (edit := removed(tool, args)):
            return None
        repo, *edit = edit
        losses = [loss] if (loss := examine(repo, *edit)) else []
    memory = seen_before(event.get("session_id", ""))
    seen = json.loads(memory.read_text()) if memory.exists() else {}
    changes, places, fixed, used = [], [], False, False
    for file, found, use, pure in losses:
        place = (repo / file).as_posix()  # not just the file, as a session can work on two repos
        fix = any(strength == 2 for strength, *_ in found)
        if new := [x for x in found if seen.get(x[1].sha, 0) < x[0]]:
            changes.append((file, new))
            fixed |= any(strength == 2 for strength, *_ in new)
            seen |= {c.sha: strength for strength, c, _ in new}
        if use:
            # Held once per file, or a clean-up of many functions would be held at each of them. Shown once per function.
            holds = pure and not fix and place not in seen
            if holds or f"{place}: {use[0]}" not in seen:
                places.append(use[1])
            used |= holds
            seen |= {f"{place}: {use[0]}": 1} | ({place: 2} if holds else {})
    if not changes and not places:
        return None
    memory.write_text(json.dumps(seen))
    evidence = why.clip("\n\n".join([describe(repo, f, found) for f, found in changes[:MAX_COMMITS]] + places[:MAX_COMMITS]), LONGEST)
    evidence = why.quoted(evidence, secrets.token_hex(8))
    if fixed:
        also = " It also shows where the code is still used." if places else ""
        return {"permissionDecision": "deny", "permissionDecisionReason": (
            f"Held once by why-is-this-here. This removes code that was added to fix something, or that came with its own tests.{also}\n\n{evidence}\n\n"
            "Check what would stop working. If something would, keep what the code does, or find another way. If nothing would, or if "
            "the user has already said they know about it, do the same again: it won't be held a second time. In your answer, "
            "tell the user what this code was for, with the commit id, and what you did about it.")}
    if used:
        return {"permissionDecision": "deny", "permissionDecisionReason": (
            f"Held once by why-is-this-here. Git history gives no clear reason for this code, but what it is part of is still in use:\n\n{evidence}\n\n"
            "Look at those places and check what they would do without these lines. If something would stop working, keep what the code does, or find "
            "another way. If nothing would, or if the user has already said they know about it, do the same again: it won't be held a second time. In "
            "your answer, tell the user what still depends on this code and what you did about it.")}
    about = ["was added for a recorded reason"] * bool(changes) + ["is part of something that is still in use"] * bool(places)
    todo = (["If that reason still holds, put the behaviour back or tell the user what is lost."] * bool(changes)
            + ["Check that the places that use it still work, and fix them or put the code back if they don't."] * bool(places))
    return {"additionalContext": f"why-is-this-here: the code this removes {' and '.join(about)}:\n\n{evidence}\n\n{' '.join(todo)}"}


def check(repo: Path, base: str) -> list[Loss]:
    """The same for every change between a commit and the working copy."""
    base = why.commit_id(repo, base) if re.fullmatch(r"[0-9a-fA-F]{4,64}", base) else why.git(
        repo, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
    changes = why.git(repo, "diff", "--name-status", "-z", "-M", "--diff-filter=MDR", base, "--").split("\0")
    found = []
    while len(changes) > 1:
        kind, file = changes.pop(0), changes.pop(0)
        now = changes.pop(0) if kind.startswith("R") else file
        if Path(file).suffix not in CODE:
            continue
        path = repo / now
        new = "" if kind == "D" or path.is_symlink() or not path.is_file() else path.read_bytes().decode("utf-8", "replace")
        if loss := examine(repo, file, why.git(repo, "show", f"{base}:{file}"), new, base):
            found.append(loss)
    return found


def report(repo: Path, base: str) -> str:
    losses = check(repo, base)
    parts = []
    if known := [describe(repo, loss.file, loss.found) for loss in losses if loss.found]:
        parts += ["This change removes code that was added for a recorded reason. Check that each reason no longer holds.", *known]
    if used := [loss.used[1] for loss in losses if loss.used]:
        parts += ["This change removes code from something that is still used. Check that these places still work.", *used]
    return "\n\n".join(parts) or "No removed code that was added for a recorded reason, or that is still used."


def main() -> None:
    """Never stands in the way of an edit because of a problem of its own, but says so if it couldn't check one."""
    answer: dict = {}

    def work() -> None:
        try:
            if found := hook(json.loads(sys.stdin.buffer.read())):
                answer["hookSpecificOutput"] = {"hookEventName": "PreToolUse", **found}
        except why.WhyError as e:  # nothing to check, for example outside a git repo
            print(f"why-is-this-here: {e}", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            answer["systemMessage"] = f"why-is-this-here could not check this edit, so it went through unchecked ({type(e).__name__}: {e})"

    worker = Thread(target=work, daemon=True)
    worker.start()
    worker.join(PATIENCE)
    late = worker.is_alive()
    if late:
        answer = {"systemMessage": f"why-is-this-here took more than {PATIENCE} seconds, so this edit went through unchecked"}
    if answer:
        print(json.dumps(answer), flush=True)
    if late:
        os._exit(0)  # without waiting for git

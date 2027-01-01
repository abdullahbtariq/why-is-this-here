"""Clues about a line whose reason nobody wrote down: what came with it, what is like it, and what uses it."""
from __future__ import annotations

import re
from pathlib import Path

import why
from guard import COMMENT, TEST_FILE, TEST_START

DEFINES = re.compile(r"\s*(?:[\w@(){}<>&:*]+ +)*?(?:def|class|func|fn|function|module|interface|struct|trait|impl)\b\s*(?:\([^)]*\)\s*)?(?:self\.)?(\w+)")
VALUE = re.compile(r"(?:export +)?(?:(?:const|let|var) +)?(\w+)(?:\s*:[^=]+)?\s*=(?!=)")  # LIMIT = 30, or const area = (w, h) => {
SHOWN = 6  # of each kind
COMMON = 40  # a name used more often than this says nothing about one line
NEAR = 60  # days between a commit and its author's others


def places(repo: Path, word: str, *flags: str) -> list[tuple[str, int, str]]:
    """Where the working copy has this word, in source files: (file, line, text)."""
    try:
        out = why.git(repo, "grep", "-n", "-w", "-I", "-z", "--no-color", "--no-column", "--full-name", "-F", *flags, "-e", word, "--", *why.CODE_FILES)
    except why.WhyError:  # git grep fails when it finds nothing
        return []
    return [(f, int(n), text.strip()) for f, n, text in (ln.split("\0", 2) for ln in out.split("\n") if ln.count("\0") >= 2)]


def code(repo: Path, words: str) -> str:
    """Lines of today's source files with these exact words, with their place, so that why_line can take over."""
    if not words.strip():
        raise why.WhyError("the search needs at least one word")
    try:
        # Without docs and changelogs, which would fill the list with descriptions of the code.
        found = why.git(repo, "grep", "-n", "-i", "-I", "--no-color", "--no-column", "--full-name", "-F", "-e", words, "--", *why.CODE_FILES).splitlines()
    except why.WhyError:
        return "No line of code has exactly this. Try one word of it."
    return "\n".join(why.clip(line, 200) for line in found[:40]) + (f"\n... and {len(found) - 40} more" if len(found) > 40 else "")


def comment_above(repo: Path, file: str, line: int) -> str:
    """The comment on or right above a line, which may explain the same thing in another place."""
    try:
        code = (repo / file).read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return ""
    found = []
    for text in reversed(code[:line - 1]):
        if not re.match(r"\s*(#|//|/?\*)", text):
            break
        found.insert(0, text.strip())
    return why.clip(" ".join(found), 300)


def listed(found: list[tuple[str, int, str]]) -> str:
    more = f"\n  ... and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    return "\n".join(f"  {f}:{n}  {why.clip(text, 160)}" for f, n, text in found[:SHOWN]) + more


def same_commit(repo: Path, c: why.Commit, file: str) -> str:
    """The tests a commit came with say what it had to achieve. Its other files say what it belonged to."""
    files = why.changed_files(repo, c.sha)
    parts = [f"  {len(files)} files: {', '.join(files[:12])}{' ...' if len(files) > 12 else ''}"]
    tests = []
    for test in [f for f in files if TEST_FILE.search(f)][:SHOWN]:
        added = [ln[1:].strip() for ln in why.file_diff(repo, c.sha, test).splitlines() if ln.startswith("+") and TEST_START.match(ln[1:])]
        tests += [f"  {test}: {why.clip(name, 160)}" for name in added[:SHOWN]]
    return "\n".join(parts + ["Tests it added:", *tests] if tests else parts + ["  It added no test that this tool recognises."])


def neighbours(repo: Path, c: why.Commit, file: str) -> str:
    """What the same person did just before and after. Work is often split over several commits."""
    email, when = why.git(repo, "log", "-1", "--format=%ae%x00%ct", c.sha).strip().split("\0")
    lines = why.git(repo, "log", "--all", "--no-merges", "--fixed-strings", f"--author=<{email}>", f"--since={int(when) - NEAR * 86400}",
                    f"--until={int(when) + NEAR * 86400}", "--format=%H%x00%ct%x00%h  %as  %s").splitlines()
    rows = sorted((abs(int(t) - int(when)), int(t), text) for sha, t, text in (ln.split("\0") for ln in lines) if sha != c.sha)[:SHOWN]
    return "\n".join(f"  {text}" for _, _, text in sorted(rows, key=lambda r: r[1])) or f"  None within {NEAR} days."


def enclosing(code: list[str], line: int) -> str:
    """The name of the function or class a line is in, or of what the line itself defines or decorates."""
    if code[line - 1].lstrip().startswith("@"):
        line = next((n for n in range(line, min(line + 10, len(code) + 1)) if DEFINES.match(code[n - 1])), line)
    if (value := VALUE.match(code[line - 1])) and not value[1].startswith("__"):
        return value[1]
    indent = len(code[line - 1]) - len(code[line - 1].lstrip())
    for n in range(line, 0, -1):
        text = code[n - 1]
        depth = len(text) - len(text.lstrip())
        if text.strip() and (n == line or depth < indent) and not text.lstrip().startswith(")"):  # that ends a long list of parameters
            if (found := DEFINES.match(text)) and not found[1].startswith("__"):  # nobody calls __init__ by its name, so its class says more
                return found[1]
            if "=>" in text and (arrow := VALUE.match(text.lstrip())):
                return arrow[1]
            indent = min(indent, depth)
    return ""


def uses(repo: Path, name: str) -> tuple[list[tuple[str, int, str]], list[tuple[str, int, str]]]:
    """Where the code and its tests mention a name, apart from its definition and comments."""
    found = [p for p in places(repo, name) if not COMMENT.match(p[2]) and name not in [d[1] for d in (DEFINES.match(p[2]), VALUE.match(p[2])) if d]]
    return [p for p in found if not TEST_FILE.search(p[0])], [p for p in found if TEST_FILE.search(p[0])]


def find(repo: Path, file: str, line: int) -> tuple[str, list[str]]:
    """The clues as text, and test files that may show what the line is for."""
    history = why.why_line(repo, file, line)
    origin = next((c for c in history if not c.cosmetic and not c.moved_from), history[-1])
    code = (repo / file).read_text(encoding="utf-8", errors="replace").split("\n")
    parts = [f"Written by {origin.sha[:10]} ({origin.date}, {origin.author}): {origin.subject}",
             f"In the same commit:\n{same_commit(repo, origin, file)}",
             f"By the same author around that time:\n{neighbours(repo, origin, file)}"]
    tests: list[str] = []

    # The rarest names on the line and the two after it that are also used elsewhere say the most about it.
    words = dict.fromkeys(re.findall(r"[^\W\d]\w{3,}", "\n".join(code[line - 1:line + 2])))
    used = {w: [p for p in places(repo, w) if p[0] != file or not line <= p[1] <= line + 2] for w in list(words)[:12]}
    # LIMIT_SECONDS and maxSize are surely names. Other words can come from a message or the language itself.
    for word in sorted((w for w in used if 0 < len(used[w]) <= COMMON), key=lambda w: (not re.search(r"\w_|[a-z][A-Z]", w), len(used[w])))[:2]:
        found = used[word]
        tests += [f for f, *_ in found if TEST_FILE.search(f)]
        notes = {note for f, n, _ in found[:20] if (note := comment_above(repo, f, n))}
        parts.append(f"Elsewhere with `{word}`:\n{listed(found)}" + "".join(f"\n  A comment there: {note}" for note in sorted(notes)[:3]))
    if name := enclosing(code, line):
        used_by, tested_by = uses(repo, name)
        tests += [f for f, *_ in tested_by]
        parts.append(f"Uses of `{name}`, which the line is in:\n{listed(used_by) or '  None found.'}")
        parts.append(f"Tests that mention `{name}`:\n{listed(tested_by) or '  None found.'}")
    tests = [f for f in why.changed_files(repo, origin.sha) if TEST_FILE.search(f) and (repo / f).is_file()] + tests
    return "\n\n".join(parts), list(dict.fromkeys(tests))[:3]


def report(repo: Path, file: str, line: int) -> tuple[str, str]:
    """The clues, which others wrote, and advice, which is ours."""
    text, tests = find(repo, file, line)
    names = " ".join(tests) or "<test files>"
    return text, (f"To see what breaks without the line, the user can run its tests in a throwaway copy:\n"
                  f"  python {Path(why.__file__).resolve().as_posix()} try {file}:{line} -- <the project's test command> {names}\n"
                  "That runs the project's own code, so ask the user before you run it.")

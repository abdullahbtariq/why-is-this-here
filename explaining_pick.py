"""Pick lines where git blame stops at a commit that didn't write them, without using this tool.

python explaining_pick.py <project> <how many> <seed> <seconds>
"""

import difflib
import io
import json
import random
import re
import subprocess
import sys
import time
import tokenize
from pathlib import Path

p, want, seed, limit = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
r = str(Path(".eval").resolve() / p)
t0 = time.time()
rnd = random.Random(seed)


def git(*a):
    return subprocess.run(
        ["git", "-C", r, "-c", "core.quotePath=false", *a],
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace",
    ).stdout


def words(s):
    return " ".join(re.findall(r"\w+|[^\w\s()\[\]{},'\"\\]", s))


def edited(sha, line):
    """The commit took away a near copy of the line, so it only edited or moved it."""
    return bool(
        difflib.get_close_matches(
            words(line),
            [
                words(x[1:])
                for x in git("show", "--format=", "--unified=0", sha, "--", "*.py").split("\n")
                if x[:1] == "-" and x[:3] != "---"
            ],
            1,
            0.75,
        )
    )


cache = {}


def text(c, f):
    if (c, f) not in cache:
        cache[c, f] = " " + words(git("show", f"{c}:{f}")) + " "
    return cache[c, f]


def origin(f, w, key):
    """The oldest commit in an unbroken chain in which the words of the line are in the file, also across renames and moves."""
    c, steps = "HEAD", 0
    while steps < 4:
        steps += 1
        rows = [
            x for x in git("log", "--follow", "--no-merges", "--format=@%H", "--name-only", c, "--", f).split("\n") if x
        ]
        hist = []
        for x in rows:
            if x[0] == "@":
                hist.append([x[1:], None])
            else:
                hist[-1][1] = x
        last = None
        for sha, name in hist:
            if name and w in text(sha, name):
                last = (sha, name)
            else:
                break
        if not last:
            return None
        sha, name = last
        par = git("rev-parse", "--verify", "-q", sha + "^").strip()
        if not par:
            return None  # the first commit of the repo explains nothing
        near = [x.split(":", 1)[1] for x in git("grep", "-l", "-F", "-e", key, par, "--", "*.py").split("\n") if x]
        moved = next((g for g in near[:40] if w in text(par, g)), None)
        if not moved:
            return sha
        c, f = par, moved
    return None


files = [
    f
    for f in git("ls-files", "*.py").split("\n")
    if f and not re.search(r"(^|/)(tests?|docs?|examples?|testing)/|(^|/)(test_|conftest|setup)", f)
]
rnd.shuffle(files)
out = []
used = set()
for f in files * 3:
    if len(out) >= want or time.time() - t0 > limit:
        break
    L = git("show", f"HEAD:{f}").split("\n")
    now = text("HEAD", f)
    bl = re.findall(r"^([0-9a-f]{40}) \d+ (\d+)", git("blame", "--porcelain", "HEAD", "--", f), re.MULTILINE)
    rnd.shuffle(bl)
    try:
        strings = {
            i
            for k in tokenize.generate_tokens(io.StringIO("\n".join(L)).readline)
            if k.start[0] != k.end[0] and "STRING" in tokenize.tok_name[k.type]
            for i in range(k.start[0], k.end[0] + 1)
        }
    except (tokenize.TokenError, SyntaxError):  # not valid for this Python version
        continue
    for sha, n in bl[:12]:
        if int(n) in strings:
            continue
        line = L[int(n) - 1]
        w = " " + words(line) + " "
        names = re.findall(r"[A-Za-z_]\w{4,}", line)
        if (
            len(w.split()) < 5
            or not names
            or now.count(w) != 1
            or re.match(r"\s*(#|\"|'|from |import |@|class |def )", line)
            or ("parent", sha) in used
        ):
            continue
        par = git("rev-parse", "--verify", "-q", sha + "^").strip()
        if not par or w not in "".join(
            text(par, g)
            for g in {
                f,
                *[
                    x
                    for x in git("show", "-M", "--format=", "--name-status", sha).replace("\n", "\t").split("\t")
                    if x.endswith(".py")
                ][:80],
            }
            if g
        ):
            continue  # blame is right
        o = origin(f, w, max(names, key=len))
        if not o or o in used or o == sha:
            continue
        m = git("log", "-1", "--format=%s%x00%b", o).split("\0")
        body = re.sub(r"^[\w-]+: .*$", "", m[1], flags=re.MULTILINE).strip()
        if re.search(
            r"format|\b(black|ruff|pyupgrade|flake8|lint|style|pep ?8|f-strings?|typing|annotations?|typos?|whitespace|merge|revert)\b",
            m[0],
            re.IGNORECASE,
        ):
            continue  # no reason for a line
        if edited(o, line):
            continue
        if len(body) < 40 and not re.search(r"#\d+", m[0] + m[1]):
            continue  # nobody wrote a reason down
        used |= {o}
        out.append(
            {
                "p": p,
                "f": f,
                "n": int(n),
                "line": line.strip(),
                "blame": sha,
                "blame_title": git("log", "-1", "--format=%s", sha).strip(),
                "origin": o,
                "title": m[0],
                "body": body[:1500],
                "date": git("log", "-1", "--format=%as", o).strip(),
            }
        )
        break
Path(f".eval/why_{p}_{seed}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
print(p, len(out), round(time.time() - t0))
[
    print(
        "  ",
        c["f"],
        c["n"],
        c["line"][:60],
        "| blame:",
        c["blame_title"][:40],
        "| origin:",
        c["origin"][:8],
        c["date"],
        c["title"][:60],
    )
    for c in out
]

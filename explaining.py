"""Does this tool explain a line better than Claude alone, when git blame points to the wrong commit?

  python explaining.py ask <out.json> <seconds> short|long    ask Claude with and without the tool (uses your Claude plan)
  python explaining.py judge <out.json> <seconds>             score the answers without knowing which side wrote them
  python explaining.py score <out.json>

Rules, fixed before the first scored question:
- 40 random lines from Werkzeug, SQLAlchemy, urllib3, WTForms and Jinja, in answers/explaining-lines.json. git blame names a commit that
  didn't write them. The right commit was found without this tool: the oldest one in an unbroken chain that has the words of the line, also
  across moves. Lines are left out if that commit only edited a near copy, only formatted, or has no written reason.
- Claude Sonnet can use git and read all files on both sides. The only difference is this tool.
- Main score: how often the answer to the short question gives the recorded reason. Claude Opus judges that, and sees the right commit
  but not which side wrote the answer. The tool is better only if a sign test gives p < 0.05. Otherwise it counts as a tie.
- Also reported: the same for the long question, answers with a wrong origin, and answers that name the right commit.
- Every answer counts. Only sessions that crash are asked again.
- Five other lines, from Requests and HTTPX, were used to try this out. Claude did about equally well on both sides.
"""

import json
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from math import comb
from pathlib import Path

import answers
import why

W = Path(__file__).resolve().parent
S = W / ".eval/empty"
S.mkdir(parents=True, exist_ok=True)
ASK = "Why is this line in {f} (line {n}) here? What was the original reason for it?\n\n    {line}\n\nExplain it in a few sentences, and say where the reason is written down."
SHORT = "Why is line {n} of {f} here?"
if sys.argv[-1] == "short":
    ASK = SHORT
GIT = "Read,Grep,Glob," + ",".join(f"Bash(git {c}:*)" for c in ("log", "show", "blame", "grep", "diff"))
TOOLS = ",".join(f"mcp__why__{t}" for t in ("search_history", "show_commit", "why_line", "find_clues", "find_code"))
JUDGE = """You check an answer to the question why a line of code exists.

The line, in {f}:
    {line}

What is known for certain. The line was first written in this commit:
<commit>
{evidence}
</commit>

The answer to check:
<answer>
{answer}
</answer>

Judge only the reason for the line, not style or length. The answer's author may have seen more history than you, so extra facts are not mistakes unless they contradict the commit.
- reason: "yes" if the answer gives the purpose that this commit records for the line, or the part of it that concerns the line. "partly" if it only gives some of it, or only describes what the line does. "no" if the recorded purpose is missing or wrong.
- wrong_origin: true if the answer says that another commit first wrote this line, or that nobody recorded a reason although this commit does.

Reply with JSON only: {{"reason": "yes|partly|no", "wrong_origin": true|false, "because": "one sentence"}}"""
mode, out = sys.argv[1], Path(sys.argv[2])
t0 = time.time()
R = json.loads(out.read_text("utf8")) if out.exists() else {}
LOCK = threading.Lock()


def save(k, v):
    with LOCK:
        R[k] = v
        out.write_text(json.dumps(R, indent=1, ensure_ascii=False) + "\n", encoding="utf8", newline="\n")


if mode == "ask":
    C = json.loads((W / "answers/explaining-lines.json").read_text("utf8"))
    limit = float(sys.argv[3])

    def one(j):
        c, arm = j
        k = f"{c['p']}:{c['f']}:{c['n']}|{arm}"
        r = W / ".eval" / c["p"]
        if k in R or time.time() - t0 > limit:
            return
        x = ["--allowedTools", GIT + ("," + TOOLS if arm == "tool" else "")]
        if arm == "tool":
            x += [
                "--mcp-config",
                json.dumps(
                    {"mcpServers": {"why": {"command": sys.executable, "args": [str(W / "why.py"), "mcp", str(r)]}}}
                ),
            ]
        try:
            d = answers.call(ASK.format(**c), "sonnet", r, *x, tools="Bash,Read,Grep,Glob")
        except why.WhyError as e:
            print(k, "failed", str(e)[:150], flush=True)
            return
        save(k, {**c, "arm": arm, "answer": d["result"], "turns": d.get("num_turns"), "ms": d.get("duration_ms")})
        print(k, d.get("num_turns"), flush=True)

    jobs = [(c, a) for c in C for a in ("plain", "tool")]
    with ThreadPoolExecutor(4) as e:
        list(e.map(one, jobs))
if mode == "judge":
    limit = float(sys.argv[3])
    ks = [k for k in R if "verdict" not in R[k]]
    random.Random(5).shuffle(ks)

    def one(k):
        if time.time() - t0 > limit:
            return
        c = R[k]
        r = W / ".eval" / c["p"]
        a = re.sub(r"\*{0,2}(RECORDED|WORKED OUT|UNKNOWN)\b[^\n.:]*[.:]?\*{0,2}", "", c["answer"])
        a = re.sub(
            r"`?(why_line|find_clues|show_commit|search_history|find_code|read_discussion)`?", "the history", a
        )  # nothing that gives away the tool
        ev = (
            why.git(r, "show", "--format=%H %as%n%n%B", "--no-patch", c["origin"])
            + "\n"
            + why.clip(why.git(r, "show", "--format=", "--unified=4", c["origin"], "--", "*.py"), 9000)
        )
        try:
            d = answers.call(JUDGE.format(**c | {"answer": a}, evidence=ev), "opus", S)
            save(k, c | {"verdict": json.loads(re.search(r"\{.*\}", d["result"], re.DOTALL)[0])})
        except (why.WhyError, ValueError, TypeError) as e:  # judged again next time
            print(k, repr(e)[:150], flush=True)

    with ThreadPoolExecutor(4) as e:
        list(e.map(one, ks))


def cites(c):
    ids = re.findall(r"\b[0-9a-f]{7,40}\b", c["answer"])
    num = set(re.findall(r"#(\d+)", c["title"] + c["body"]))
    return any(c["origin"].startswith(i) for i in ids) or bool(
        num & set(re.findall(r"(?:#|issues?/|pull/|PR )(\d+)", c["answer"]))
    )


ks = sorted({k.split("|")[0] for k in R})
ks = [k for k in ks if k + "|plain" in R and k + "|tool" in R]
print("cases", len(ks))


def line(name, f):
    a = [bool(f(R[k + "|plain"])) for k in ks]
    b = [bool(f(R[k + "|tool"])) for k in ks]
    g = sum(y and not x for x, y in zip(a, b))
    lost = sum(x and not y for x, y in zip(a, b))
    n = g + lost
    print(
        f"{name:42} plain {sum(a):3}  tool {sum(b):3}  gained {g} lost {lost} p={min(1, 2 * sum(comb(n, i) for i in range(min(g, lost) + 1)) / 2**n) if n else 1:.3g}"
    )


line("names the commit that wrote it", cites)
if ks and all("verdict" in R[k + a] for k in ks for a in ("|plain", "|tool")):
    line("gives the recorded reason", lambda c: c["verdict"]["reason"] == "yes")
    line("wrong origin / says none recorded", lambda c: c["verdict"]["wrong_origin"])
for a in ("plain", "tool"):
    v = [R[k + "|" + a] for k in ks]
    if v:
        print(
            a,
            "steps",
            round(sum(x["turns"] for x in v) / len(v), 1),
            "seconds",
            round(sum(x["ms"] or 0 for x in v) / len(v) / 1000),
        )

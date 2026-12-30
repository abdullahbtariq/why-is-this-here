"""The GitHub discussion behind a commit: its pull request or issue, with the comments. And the text of all issues, for the search.

It reads from api.github.com, and only when asked to.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from contextlib import closing
from http.client import HTTPException
from pathlib import Path

import why

API = "https://api.github.com/repos"
KEEP_DAYS = 30  # replies are saved in .git/why/github, because GitHub allows only 60 requests an hour without a token
LINK = re.compile(r"(?:#|/(?:issues|pull)/)(\d+)\b")


def github_name(repo: Path) -> str:
    # In a fork, the discussions are usually in the original repo, which is called upstream by convention.
    remotes = why.git(repo, "remote").split()
    url = why.git(repo, "remote", "get-url", "upstream" if "upstream" in remotes else "origin").strip()
    found = re.search(r"(?:^|[@/])(?:www\.)?github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)
    if not found:
        raise why.WhyError("this repo's origin isn't on GitHub, so there is no discussion to read")
    return found[1]


def get(repo: Path, path: str) -> dict | list:
    """One reply from GitHub's API, saved for a while."""
    saved = why.git_path(repo, "why/github") / (re.sub(r"\W+", "-", path) + ".json")
    if saved.exists() and time.time() - saved.stat().st_mtime < KEEP_DAYS * 86400:
        return json.loads(saved.read_text(encoding="utf-8"))
    text = ask(repo, path)
    try:
        saved.parent.mkdir(parents=True, exist_ok=True)
        partial = saved.with_suffix(f".{os.getpid()}.tmp")
        partial.write_text(text, encoding="utf-8")
        partial.replace(saved)
    except OSError:  # a read-only repo works too, just without saving
        pass
    return json.loads(text)


def ask(repo: Path, path: str) -> str:
    request = urllib.request.Request(f"{API}/{github_name(repo)}/{path}", headers={
        "Accept": "application/vnd.github+json", "User-Agent": "why-is-this-here"})
    if token := os.environ.get("GITHUB_TOKEN"):
        request.add_unredirected_header("Authorization", f"Bearer {token}")  # never passed on to another address
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        raise why.WhyError({
            401: "GitHub rejected GITHUB_TOKEN",
            403: "GitHub's hourly limit is used up. Set GITHUB_TOKEN to raise it, or try again later",
            404: "GitHub has nothing there. A private repo needs a GITHUB_TOKEN that can read it",
            429: "GitHub's hourly limit is used up. Set GITHUB_TOKEN to raise it, or try again later",
        }.get(e.code, f"GitHub answered with error {e.code}")) from e
    except (OSError, HTTPException) as e:
        raise why.WhyError(f"could not reach GitHub: {e}") from e


def save_issues(repo: Path) -> int:
    """Get the title and opening post of every issue and pull request, 100 per request. Stopping is fine: the next run goes on."""
    path = why.git_path(repo, "why/issues.sqlite")
    path.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path, timeout=60)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS issues (number INTEGER PRIMARY KEY, title, body, pull, updated)")
        page = 1
        while True:
            # In order of the last change, so that the newest one saved shows where to go on.
            since = db.execute("SELECT max(updated) FROM issues").fetchone()[0] or "2000-01-01T00:00:00Z"  # for 1970, GitHub finds nothing
            found = json.loads(ask(repo, f"issues?state=all&sort=updated&direction=asc&per_page=100&since={since}&page={page}"))
            with db:
                db.executemany("INSERT OR REPLACE INTO issues VALUES (?,?,?,?,?)", (
                    (i["number"], i["title"], shown(i.get("body"))[:1500], "pull_request" in i, i["updated_at"]) for i in found))
            count = db.execute("SELECT count(*) FROM issues").fetchone()[0]
            if len(found) < 100:
                return count
            print(f"{count} issues and pull requests saved", flush=True)
            page = page + 1 if found[-1]["updated_at"] == since else 1  # over 100 changed in the same second


def shown(text: str | None) -> str:
    """Without HTML comments, which readers on GitHub never see."""
    return re.sub(r"<!--.*?(?:-->|\Z)", "", text or "", flags=re.DOTALL).strip()


def pull_request(repo: Path, sha: str) -> int | None:
    """The pull request that brought a commit in. Found in the history if possible, which needs no request."""
    subject = why.git(repo, "log", "-1", "--format=%s", sha).strip()
    if found := re.search(r"\(#(\d+)\)$|^Merge pull request #(\d+)", subject):
        return int(found[1] or found[2])
    tip = "HEAD"
    while True:
        # The oldest commit on the main line that contains this one is the merge that brought it in.
        line = why.git(repo, "rev-list", "--first-parent", tip, f"^{sha}").split()
        contains = set(why.git(repo, "rev-list", "--ancestry-path", f"{sha}..{tip}").split())
        merge = next((s for s in reversed(line) if s in contains), None)
        if not merge:
            break
        parents, _, title = why.git(repo, "log", "-1", "--format=%P%x00%s", merge).strip().partition("\0")
        if sha in parents.split()[:1]:
            break  # it was committed straight to this line
        if found := re.match(r"Merge pull request #(\d+)", title):
            return int(found[1])
        tip = parents.split()[1] if " " in parents else sha  # a merged branch: look at the merges inside it
    pulls = get(repo, f"commits/{sha}/pulls")
    return pulls[0]["number"] if pulls else None


def said(item: dict, size: int) -> str:
    """One post with its author and role."""
    role = item.get("author_association", "NONE").lower().replace("_", " ")
    who = (item.get("user") or {}).get("login", "deleted account")
    return f"{who} ({'no role in the project' if role == 'none' else role}), {item['created_at'][:10]}:\n{why.clip(shown(item.get('body')), size)}"


def thread(repo: Path, number: int, kind: str = "issues") -> tuple[str, str]:
    """An issue or pull request as text, and its opening post, which may link to others. Takes one to three requests."""
    top = get(repo, f"{kind}/{number}")
    replies = get(repo, f"issues/{number}/comments?per_page=100") if top["comments"] else []
    if top.get("review_comments"):  # only known when asking for a pull request
        replies = replies + get(repo, f"pulls/{number}/comments?per_page=100")
    people = [r for r in replies if (r.get("user") or {}).get("type") != "Bot" and (r.get("body") or "").strip()]
    people.sort(key=lambda r: r["created_at"])
    title = f"{'Pull request' if kind == 'pulls' or 'pull_request' in top else 'Issue'} #{number}: {top['title']}"
    return "\n\n".join([title, said(top, 3000), *(said(r, 800) for r in people)]), top.get("body") or ""


def read(repo: Path, sha: str) -> str:
    """The pull request behind a commit, and up to two issues that it or the commit message links to."""
    sha = why.commit_id(repo, sha)
    message = why.git(repo, "log", "-1", "--format=%B", sha)
    number = pull_request(repo, sha)
    parts, links = [], message
    if number:
        text, opening = thread(repo, number, "pulls")
        parts.append(why.clip(text, 9000))
        links += opening
    for other in [n for n in dict.fromkeys(map(int, LINK.findall(links))) if n != number][:2]:
        try:
            parts.append(why.clip(thread(repo, other)[0], 5000))
        except why.WhyError as e:
            parts.append(f"#{other} could not be read: {e}")
    return "\n\n----\n\n".join(parts) or "This commit has no pull request and names no issue."

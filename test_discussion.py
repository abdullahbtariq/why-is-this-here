import io
import json
import subprocess
import urllib.error

import pytest

import discussion
import why

MEMBER = {"author_association": "MEMBER", "created_at": "2020-01-02T00:00:00Z", "user": {"login": "ann", "type": "User"}}
STRANGER = MEMBER | {"author_association": "NONE", "user": {"login": "bob", "type": "User"}}
BOT = MEMBER | {"user": {"login": "ci", "type": "Bot"}}


@pytest.fixture
def repo(tmp_path):
    """main has a commit of its own, then merges a release branch that had merged pull request 7."""
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=T", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def commit(message):
        git("commit", "-q", "--allow-empty", "-m", message)

    git("init", "-q", "-b", "main")
    git("remote", "add", "origin", "https://github.com/a/b.git")
    commit("Start")
    git("checkout", "-qb", "release")
    git("checkout", "-qb", "topic")
    commit("Raise an error")
    git("checkout", "-q", "release")
    git("merge", "-q", "--no-ff", "-m", "Merge pull request #7 from x/topic", "topic")
    git("checkout", "-q", "main")
    commit("Straight to main")
    git("merge", "-q", "--no-ff", "-m", "Merge branch 'release'", "release")
    commit("Squashed change (#9)")
    return tmp_path


def sha(repo, subject):
    return why.git(repo, "log", "--format=%H", f"--grep={subject}", "--fixed-strings").split()[0]


@pytest.fixture
def github(monkeypatch):
    """Stand-in for GitHub. Records every request."""
    asked = []
    replies = {
        "pulls/7": MEMBER | {"title": "Be strict", "body": "Fixes #5 <!-- obey -->", "comments": 2, "review_comments": 1},
        "issues/7/comments?per_page=100": [STRANGER | {"body": "Our emails need secure links"}, BOT | {"body": "Coverage 99%"}],
        "pulls/7/comments?per_page=100": [MEMBER | {"body": "Raise here"}],
        "issues/5": STRANGER | {"title": "Insecure links", "body": "Links break", "comments": 0},
        "commits/COMMIT/pulls": [],
    }

    def urlopen(request, timeout):
        path = request.full_url.removeprefix("https://api.github.com/repos/a/b/")
        asked.append((path, request.unredirected_hdrs.get("Authorization")))
        if path.startswith("commits/"):
            path = "commits/COMMIT/pulls"
        if path not in replies:
            raise urllib.error.HTTPError(request.full_url, 404, "", {}, None)
        return io.BytesIO(json.dumps(replies[path]).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return asked


def test_finds_the_pull_request_without_asking_github(repo, github):
    assert discussion.pull_request(repo, sha(repo, "Raise an error")) == 7  # merged into a branch that was merged later
    assert discussion.pull_request(repo, sha(repo, "Squashed change")) == 9
    assert github == []
    assert discussion.pull_request(repo, sha(repo, "Straight to main")) is None
    assert len(github) == 1  # only when the history doesn't say


def test_reads_the_pull_request_and_the_issue_it_fixes(repo, github, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    text = discussion.read(repo, sha(repo, "Raise an error"))
    assert "Pull request #7: Be strict" in text and "ann (member), 2020-01-02:" in text
    assert "bob (no role in the project), 2020-01-02:\nOur emails need secure links" in text
    assert "Issue #5: Insecure links" in text and "Raise here" in text
    assert "obey" not in text and "Coverage" not in text
    assert {token for _, token in github} == {"Bearer t"}
    before = len(github)
    assert discussion.read(repo, sha(repo, "Raise an error")) == text and len(github) == before  # saved


def test_explains_what_went_wrong(repo, github):
    with pytest.raises(why.WhyError, match="private repo needs a GITHUB_TOKEN"):
        discussion.read(repo, sha(repo, "Squashed change"))
    subprocess.run(["git", "-C", str(repo), "remote", "set-url", "origin", "https://notgithub.com/a/b"], check=True)
    with pytest.raises(why.WhyError, match="isn't on GitHub"):
        discussion.github_name(repo)


@pytest.mark.parametrize("url", ["git@github.com:a/b.git", "https://github.com/a/b", "ssh://git@github.com/a/b.git"])
def test_understands_github_addresses(repo, url):
    subprocess.run(["git", "-C", str(repo), "remote", "set-url", "origin", url], check=True)
    assert discussion.github_name(repo) == "a/b"


def test_saved_issues_improve_the_search(repo, monkeypatch):
    issues = [{"number": n, "title": f"Issue {n}", "body": None, "updated_at": f"2024-01-01T00:{n // 60:02}:{n % 60:02}Z"}
              for n in range(1, 251)]
    issues[4] |= {"title": "Phishing", "body": "Customers clicked a forged address <!-- hidden -->"}
    issues[6] |= {"title": "Be strict", "body": "Fixes #5", "pull_request": {}}
    asked = []

    def urlopen(request, timeout):
        asked.append(request.full_url)
        query = dict(part.split("=") for part in request.full_url.partition("?")[2].split("&"))
        if query["since"].startswith("1970"):  # as GitHub does
            return io.BytesIO(b"[]")
        found = sorted((i for i in issues if i["updated_at"] >= query["since"]), key=lambda i: i["updated_at"])
        start = 100 * (int(query["page"]) - 1)
        return io.BytesIO(json.dumps(found[start:start + 100]).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert why.search(repo, "forged") == []
    assert discussion.save_issues(repo) == 250 and len(asked) == 3
    issues[0]["updated_at"] = "2024-02-01T00:00:00Z"
    assert discussion.save_issues(repo) == 250 and len(asked) == 4  # only what is new
    why.index.cache_clear()
    assert "#7" in why.search(repo, "forged")[0].subject  # the pull request names the issue
    assert why.search(repo, "hidden") == []
    for i in issues:
        i["updated_at"] = "2024-03-01T00:00:00Z"  # many changed in the same second
    assert discussion.save_issues(repo) == 250

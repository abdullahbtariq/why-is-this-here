import subprocess

import pytest

import vectors
import why


@pytest.fixture
def repo(tmp_path):
    def commit(message, text, name="app.py"):
        (tmp_path / name).write_text(text, encoding="utf-8")
        run("add", ".")
        run("commit", "-qm", message)

    def run(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=T", "-c", "user.email=t@example.com",
                        "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args], check=True)

    run("init", "-q")
    commit("Add client", "import x\nWAIT = 1\n")
    commit("Wait longer: the bank API drops fast retries\n\nSeen in the March outage.", "import x\nWAIT = f('a', 30)\n")
    commit("Run formatter", 'import x\nWAIT = f("a", 30,)\n')
    commit("Unrelated docs", "hello\n", "readme.md")
    return tmp_path


def test_line_history_flags_formatting(repo):
    found = why.why_line(repo, "app.py", 2)
    assert [(c.subject.split()[0], c.cosmetic) for c in found] == [("Run", True), ("Wait", False), ("Add", False)]
    assert found[1].body == "Seen in the March outage."


def test_shows_which_function_a_repeated_line_is_in(repo):
    body = "        # same comment\n" + "        step()\n" * 9 + "        return 1  # end\n"
    code = f"class Group:\n    def get(self):\n{body}\n    def list(\n        self,\n    ):\n{body}"
    (repo / "app.py").write_text(code, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com",
                    "commit", "-qam", "Add group"], check=True)
    last = code.count("\n")
    shown = why.around(repo, "app.py", last)
    assert "class Group" in shown and "def list(" in shown and "def get" not in shown
    assert shown.splitlines()[-1] == f">{last:>5}          return 1  # end"
    assert why.around(repo, "app.py", 1).startswith(">    1  class Group:")
    assert "today:" in why.explain(repo, "app.py", 1)


def test_line_number_follows_uncommitted_edits(repo):
    (repo / "app.py").write_text('import x\nnew = 1\nWAIT = f("a", 30,)\n', encoding="utf-8")
    assert len(why.why_line(repo, "app.py", 3)) == 3
    with pytest.raises(why.WhyError, match="not committed"):
        why.why_line(repo, "app.py", 2)


def test_history_survives_rename(repo):
    subprocess.run(["git", "-C", str(repo), "mv", "app.py", "client.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com",
                    "commit", "-qm", "Rename"], check=True)
    assert why.why_line(repo, "client.py", 2)[1].subject.startswith("Wait")


def test_search(repo):
    assert why.search(repo, 'bank "retry"')[0].subject.startswith("Wait")  # stemming, and quotes are safe
    assert why.search(repo, "zebra") == []
    with pytest.raises(why.WhyError):
        why.search(repo, "?!")


def test_search_finds_changed_code_but_not_changelogs(repo):
    git = ["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false"]
    (repo / "app.py").write_text("import x\ndef walk_modules_iter(): pass\n", encoding="utf-8")
    (repo / "CHANGES.md").write_text("- Added a zebra.\n", encoding="utf-8")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "Tidy up"], check=True)
    assert why.search(repo, "walk_modules_iter")[0].subject == "Tidy up"
    assert why.search(repo, "zebra") == []
    head = why.git(repo, "rev-parse", "HEAD").strip()
    saved = why.saved_code_words(repo, [head])
    assert "walk_modules_iter" in saved[head] and len(saved) == 5
    why.code_words, original = None, why.code_words  # a second run must read everything from the saved file
    try:
        assert why.saved_code_words(repo, [head]) == saved
    finally:
        why.code_words = original


@pytest.mark.parametrize("bad", ["--output=x", "HEAD", ""])
def test_show_rejects_non_ids(repo, bad):
    with pytest.raises(why.WhyError):
        why.show(repo, bad)


def test_paths_cannot_leave_the_repo(repo):
    with pytest.raises(why.WhyError):
        why.why_line(repo, "../secret.txt", 1)


@pytest.mark.parametrize("old, new, expected", [
    (["f('a', 'b')"], '    "b",', True),       # call split over lines
    (["f(", "  1,", "  2)"], "f(1, 2)", True),  # call joined onto one line
    (["f(a, b)"], "f(b, a)", False),
    (["x = 1"], "x = 2", False),
    ([], "x = 1", False),
])
def test_line_was_there(old, new, expected):
    diff = "\n".join(["@@ -1 +1 @@", *(f"-{line}" for line in old), f"+{new}"])
    assert why.line_was_there(diff) is expected


def test_replaced_lines():
    diff = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n@@ -5,2 +5 @@ def f():\n-c\n-d\n+e\n@@ -9,0 +9,2 @@\n+g\n+h"
    assert [why.replaced_lines(diff, n) for n in (1, 5, 6, 10)] == [["-a"], ["-c", "-d"], [], []]


def test_small_deletion_is_a_real_change(repo):
    (repo / "app.py").write_text('import x\nWAIT = f("a")\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com",
                    "commit", "-qam", "Drop the wait"], check=True)
    assert not why.why_line(repo, "app.py", 2)[0].cosmetic


def test_follows_a_line_moved_to_another_file(repo):
    line = "RETRY_LIMIT_FOR_BANK = compute_limit(30)\n"
    git = ["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false"]
    steps = [("Limit retries", {"app.py": "import x\n" + line}),
             ("Split files", {"app.py": "import x\n", "limits.py": "import y\n" + line})]
    for message, files in steps:
        for name, text in files.items():
            (repo / name).write_text(text, encoding="utf-8")
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-qm", message], check=True)
    found = why.why_line(repo, "limits.py", 2)
    assert (found[0].subject, found[0].moved_from) == ("Split files", "app.py")
    assert found[1].subject == "Limit retries"

    # The same line in a new file isn't a move if the commit left the old file alone.
    (repo / "other.py").write_text(line, encoding="utf-8")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "Add other"], check=True)
    assert [(c.subject, c.moved_from) for c in why.why_line(repo, "other.py", 1)] == [("Add other", "")]


def test_search_by_meaning(repo, monkeypatch):
    np = pytest.importorskip("numpy")
    # Stand-in for a model: "sluggish" and "Wait" point the same way although they share no words.
    monkeypatch.setattr(vectors, "embed", lambda texts, timeout=0: np.array(
        [[1.0, 0.0] if "Wait" in t or "sluggish" in t else [0.0, 1.0] for t in texts], dtype=np.float32))
    assert why.search(repo, "sluggish") == []
    commits = why.parse_log(why.git(repo, "log", f"--format={why.FIELDS}"))
    assert vectors.build(why.vector_cache(repo), commits) == 4
    assert vectors.build(why.vector_cache(repo), commits) == 0  # nothing new, nothing recomputed
    assert why.search(repo, "sluggish")[0].subject.startswith("Wait")


def test_search_works_when_ollama_is_down(repo, monkeypatch):
    np = pytest.importorskip("numpy")
    cache = why.vector_cache(repo)
    cache.parent.mkdir(parents=True)
    np.savez(cache, shas=np.array(["0" * 40]), vectors=np.ones((1, 2)))
    monkeypatch.setattr(vectors, "URL", "http://127.0.0.1:9")
    assert why.search(repo, "bank")[0].subject.startswith("Wait")


def test_fuse_rewards_agreement():
    assert why.fuse(["a", "b"], ["b", "c"])[0] == "b"

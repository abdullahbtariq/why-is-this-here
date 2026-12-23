import subprocess

import pytest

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


def test_small_deletion_is_a_real_change(repo):
    (repo / "app.py").write_text('import x\nWAIT = f("a")\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com",
                    "commit", "-qam", "Drop the wait"], check=True)
    assert not why.why_line(repo, "app.py", 2)[0].cosmetic

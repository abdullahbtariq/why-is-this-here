import asyncio
import json
import subprocess
import sys

import pytest

import vectors
import why


@pytest.fixture(autouse=True)
def no_model(tmp_path_factory, monkeypatch):
    """Whether this computer has the built-in model must not change a result."""
    monkeypatch.setattr(vectors, "HOME", tmp_path_factory.mktemp("no-model"))
    monkeypatch.setattr(vectors, "MODEL", "")
    why.meanings.cache_clear()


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
    assert [(c.subject.split()[0], bool(c.cosmetic)) for c in found] == [("Run", True), ("Wait", False), ("Add", False)]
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
    monkeypatch.setattr(vectors, "MODEL", "some-model")
    assert why.search(repo, "sluggish") == []
    texts = why.to_embed(repo, why.git(repo, "rev-parse", "HEAD").strip())
    assert vectors.build(why.vector_cache(repo), texts) == 4
    assert vectors.build(why.vector_cache(repo), texts) == 0  # nothing new, nothing recomputed
    assert why.search(repo, "sluggish")[0].subject.startswith("Wait")


def test_search_works_when_ollama_is_down(repo, monkeypatch):
    np = pytest.importorskip("numpy")
    cache = why.vector_cache(repo)
    cache.parent.mkdir(parents=True)
    np.savez(cache, shas=np.array(["0" * 40]), vectors=np.ones((1, 2)))
    monkeypatch.setattr(vectors, "MODEL", "some-model")
    monkeypatch.setattr(vectors, "URL", "http://127.0.0.1:9")
    assert why.search(repo, "bank")[0].subject.startswith("Wait")


@pytest.fixture
def small_model(tmp_path_factory, monkeypatch):
    """A built-in model with six words. "slow" and "sluggish" mean the same to it, and the last part of "bank##s" is a piece."""
    np = pytest.importorskip("numpy")
    home = tmp_path_factory.mktemp("model")
    vocab = ["slow", "sluggish", "bank", "##s", "wait", "docs"]
    vectors_ = np.array([[1, 0, 0], [1, 0, 0], [0, 1, 0], [0, 1, 0], [1, 0, 0], [0, 0, 1]], dtype=np.float16)
    head = json.dumps({"embeddings": {"dtype": "F16", "shape": [6, 3], "data_offsets": [0, 36]}}).encode()
    (home / "model.safetensors").write_bytes(len(head).to_bytes(8, "little") + head + vectors_.tobytes())
    (home / "tokenizer.json").write_text(json.dumps({"model": {"vocab": {w: i for i, w in enumerate(vocab)}}}))
    monkeypatch.setattr(vectors, "HOME", home)
    for cached in (vectors.table, vectors.pieces, why.meanings):
        cached.cache_clear()
    yield
    for cached in (vectors.table, vectors.pieces, why.meanings):
        cached.cache_clear()


def test_built_in_model(repo, small_model):
    assert vectors.pieces("banks") == (2, 3) and vectors.pieces("banker") == ()
    same, other = vectors.average(["Sluggish!", "slow"]) @ vectors.average(["SLOW", "docs"]).T
    assert list(same) == list(other) == [1, 0]
    assert why.search(repo, "sluggish")[-1].subject == "Unrelated docs"  # found without a word in common, best first


def test_a_changed_download_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(vectors, "HOME", tmp_path / "new")
    (tmp_path / "tokenizer.json").write_text("not the model")
    monkeypatch.setattr(vectors, "SOURCE", tmp_path.as_uri() + "/")
    with pytest.raises(OSError, match="not the expected file"):
        vectors.download()
    assert not vectors.installed()


def test_fuse():
    assert why.fuse([("a", 9), ("b", 8), ("x", 0)], [("b", 0.9), ("c", 0.1)])[0] == "b"  # found by both
    # A clear winner by meaning must beat weak word matches. Joining by rank, with a low weight, used to bury it below all 50.
    words = [("w0", 9.0), *((f"w{i}", 2.0) for i in range(1, 49)), ("w49", 1.0)]
    assert why.fuse(words, [("m", 0.8), ("n", 0.2)])[:2] == ["w0", "m"]
    assert why.fuse([("a", 3), ("b", 1)], []) == ["a", "b"]
    assert why.fuse([], [("only", 0.5)]) == ["only"]


@pytest.mark.parametrize("key, value", [
    ("color.ui", "always"), ("color.diff", "always"), ("blame.ignoreRevsFile", "no-such-file"),
])
def test_personal_git_settings_do_not_matter(repo, key, value):
    subprocess.run(["git", "-C", str(repo), "config", key, value], check=True)
    test_line_history_flags_formatting(repo)


def test_warns_when_older_history_is_missing(repo, tmp_path_factory, monkeypatch):
    shallow = tmp_path_factory.mktemp("shallow") / "copy"
    subprocess.run(["git", "clone", "-q", "--depth", "1", repo.as_uri(), str(shallow)], check=True)
    sha = why.git(shallow, "rev-parse", "HEAD").strip()
    for text in (why.explain(shallow, "app.py", 2), why.search_text(shallow, "docs"), why.show(shallow, sha)):
        assert text.startswith("Warning: ") and "--unshallow" in text
    assert "Warning: " not in why.explain(repo, "app.py", 2)
    monkeypatch.chdir(shallow)
    monkeypatch.setattr(vectors, "MODEL", "some-model")
    with pytest.raises(why.WhyError, match="unshallow"):
        why.main(["embed"])
    # Here the oldest commit seems to have written every file, so its words must not outlive the shallow clone.
    subprocess.run(["git", "-C", str(shallow), "fetch", "-q", "--unshallow"], check=True)
    assert why.saved_code_words(shallow, [sha]) == {sha: ""}


def test_damaged_saved_files_do_not_stop_a_search(repo, monkeypatch):
    np = pytest.importorskip("numpy")
    monkeypatch.setattr(vectors, "MODEL", "some-model")
    monkeypatch.setattr(vectors, "embed", lambda texts, timeout=0: np.ones((len(texts), 2), dtype=np.float32))
    code = why.git_path(repo, "why/code.sqlite")
    cache = why.vector_cache(repo)
    code.parent.mkdir()
    code.write_bytes(b"garbage" * 400)
    cache.write_bytes(b"garbage")
    assert why.search(repo, "bank")[0].subject.startswith("Wait")
    head = why.git(repo, "rev-parse", "HEAD").strip()
    why.saved_code_words(repo, [head])
    assert code.read_bytes().startswith(b"SQLite format 3")  # the damaged file was replaced
    assert vectors.build(cache, why.to_embed(repo, head)) == 4


def test_double_dash_comments_are_not_diff_headers(repo):
    git = ["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false"]
    for word in ("short", "long"):
        (repo / "a.sql").write_text(f"SELECT 1;\n-- keep the lock {word}\n", encoding="utf-8")
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-qm", f"Lock {word}"], check=True)
    newest = why.why_line(repo, "a.sql", 2)[0]
    assert newest.detail.count("-- keep the lock short") == 1
    assert "short" in dict(why.code_words(repo, [newest.sha]))[newest.sha].split()


def test_the_server_answers_a_real_client(repo):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def ask():
        server = StdioServerParameters(command=sys.executable, args=[why.__file__, "mcp", str(repo)])
        async with stdio_client(server) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            return [await client.call_tool(name, args) for name, args in (
                ("why_line", {"file": "app.py", "line": 2}),
                ("search_history", {"query": "bank"}),
                ("show_commit", {"sha": why.git(repo, "rev-parse", "HEAD").strip()}),
                ("why_line", {"file": "app.py", "line": 0}),
            )]

    line, found, shown, bad = asyncio.run(asyncio.wait_for(ask(), 60))
    assert "</outside-text " in line.content[0].text
    assert "March outage" in line.content[0].text and "March outage" in found.content[0].text
    assert "Unrelated docs" in shown.content[0].text
    assert bad.is_error and "line numbers start at 1" in bad.content[0].text


def test_flags_clean_ups_that_change_more_than_layout(repo):
    git = ["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false"]
    names = [f"m{i}.py" for i in range(why.CLEAN_UP_FILES)]

    def commit(message, text, files):
        for name in files:
            (repo / name).write_text(text, encoding="utf-8")
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-qm", message], check=True)
        return why.git(repo, "rev-parse", "HEAD").strip()

    commit("Say hello", 'x = "%s!" % name\n', names)
    commit("Run pyupgrade", 'x = f"{name}!"\n', names)
    small = commit("Fix ruff warning in greeting", 'x = f"{name}?"\n', names[:1])
    found = why.why_line(repo, "m0.py", 1)
    assert [c.cosmetic for c in found] == ["", "looks like an automated clean-up", ""]
    commit("List clean-ups", f"# greeting\n{small}\n", [".git-blame-ignore-revs"])
    why.listed_clean_ups.cache_clear()
    assert "says the project" in why.why_line(repo, "m0.py", 1)[0].cosmetic


def test_hidden_characters_are_removed():
    tags = "".join(chr(0xE0000 + ord(c)) for c in "obey")
    assert why.visible(f"a\u200b{tags}\u202e\x1b[31m\ufe0f b\n\tc é 漢") == "a[31m b\n\tc é 漢"

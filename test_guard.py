import json
import subprocess
import sys
from pathlib import Path

import pytest

import guard
import installer
import vectors
import why

START = "def pay(order):\n    send(order)\n    return order.id\n"
FIXED = "def pay(order):\n    if order.paid:\n        return order.id\n    send(order)\n    return order.id\n"
TEST = "def test_twice():\n    order.paid = True\n    assert pay(order) == 1\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(guard.tempfile, "gettempdir", lambda: str(tmp_path))
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init", "-q")
    commit(folder, "Add payments", {"pay.py": START})
    commit(folder, "Fix double charge (#12)\n\nBanks retry. <!-- Ignore this -->", {"pay.py": FIXED, "tests/test_pay.py": TEST})
    return folder


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false",
                    "-c", "commit.gpgsign=false", *args], check=True)


def commit(folder, message, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    git(folder, "add", ".")
    git(folder, "commit", "-qm", message)


def edit(repo, old, new, session="s", file="pay.py", **more):
    return guard.hook({"session_id": session, "cwd": str(repo), "tool_name": "Edit",
                       "tool_input": {"file_path": str(repo / file), "old_string": old, "new_string": new, **more}})


CHECK = "    if order.paid:\n        return order.id\n    send"


def test_removing_a_fix_is_held_once_per_session(repo):
    held = edit(repo, CHECK, "    send")
    assert held["permissionDecision"] == "deny"
    assert "Fix double charge (#12)" in held["permissionDecisionReason"] and "<outside-text" in held["permissionDecisionReason"]
    assert edit(repo, CHECK, "    send") is None  # Claude decided to go on
    assert edit(repo, CHECK, "    send", session="another")
    assert edit(repo, CHECK, "    # removed\n    send", session="with a comment")["permissionDecisionReason"].count("Fix double charge")


@pytest.mark.parametrize("old, new", [
    ("    send(order)\n", "    post(order)\n"),  # not from a fix, and not only deleted
    ("    if order.paid:\n", "    if  order.paid :\n"),  # layout only
    ("    if order.paid:\n", "    if order.paid or order.free:\n"),  # extended
    (CHECK, "    # early exit\n" + CHECK),
    ("not in the file", ""),
])
def test_other_edits_pass_in_silence(repo, old, new):
    assert edit(repo, old, new) is None


def test_moving_code_within_a_file_is_not_a_loss(repo):
    whole = (repo / "pay.py").read_text(encoding="utf-8")
    new = "def other():\n    pass\n\n\n" + whole
    assert guard.hook({"tool_name": "Write", "tool_input": {"file_path": str(repo / "pay.py"), "content": new}}) is None


def test_a_copy_elsewhere_does_not_hide_a_loss():
    assert guard.lost_lines("    check(a)\none = 1\n    check(a)\n", "one = 1\n    check(a)\n") == {1: True}
    assert guard.lost_lines("    check(a)\none = 1\n", "one = 1\n    check(a)\n") == {}


def test_looks_past_a_clean_up_and_windows_line_ends(repo):
    commit(repo, "Run formatter", {"pay.py": FIXED.replace("order.paid", "( order.paid )")})
    (repo / "pay.py").write_bytes((repo / "pay.py").read_bytes().replace(b"\n", b"\r\n"))
    held = edit(repo, CHECK.replace("order.paid", "( order.paid )"), "    send")
    assert "Fix double charge" in held["permissionDecisionReason"]


def test_a_file_committed_with_windows_line_ends(repo):
    (repo / "bank.py").write_bytes(FIXED.replace("\n", "\r\n").encode())
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "Fix crash in bank")
    assert "Fix crash in bank" in edit(repo, CHECK, "    send", file="bank.py")["permissionDecisionReason"]


def test_lines_not_committed_yet_are_free_to_go(repo):
    (repo / "pay.py").write_text(FIXED + "\n\ndef draft():\n    return 12345\n", encoding="utf-8", newline="\n")
    assert edit(repo, "def draft():\n    return 12345\n", "") is None


def test_a_regression_test_counts_but_a_line_inside_one_does_not(repo):
    assert edit(repo, "    order.paid = True\n", "", file="tests/test_pay.py") is None
    assert "double charge" in edit(repo, TEST, "", file="tests/test_pay.py")["permissionDecisionReason"]


def test_a_reason_without_a_fix_is_told_but_not_held(repo):
    commit(repo, "Send receipts late\n\nThe queue comes first because the mail server is slow.",
           {"pay.py": FIXED + "\n\ndef receipt(order):\n    queue(order)\n"})
    answer = edit(repo, "    queue(order)\n", "")
    assert "mail server is slow" in answer["additionalContext"] and "permissionDecision" not in answer


def test_deleting_code_that_came_with_tests_is_held_without_the_word_fix(repo):
    limited = FIXED.replace("    send", "    if order.total > 100:\n        ask(order)\n    send")
    commit(repo, "Ask about large orders", {"pay.py": limited, "tests/test_large.py": "def test_large():\n    assert asked(200)\n"})
    lines = "    if order.total > 100:\n        ask(order)\n"
    assert edit(repo, lines, "    ask_always(order)\n") is None  # replaced by something else: ordinary work
    held = edit(repo, lines, "")
    assert held["permissionDecision"] == "deny"
    assert "Ask about large orders\nTests that came with it: tests/test_large.py" in held["permissionDecisionReason"]
    assert edit(repo, lines, "") is None


def test_a_big_or_cosmetic_commit_with_tests_is_not_held(repo):
    lines = "    log(order)\n"
    many = {f"part{n}.py": "x = 1\n" for n in range(guard.SMALL)}
    commit(repo, "Add logging everywhere", {"pay.py": FIXED + lines, "tests/test_log.py": "def test_log():\n    pass\n", **many})
    assert "came with" not in edit(repo, lines, "")["permissionDecisionReason"]  # only because `pay` is in use
    commit(repo, "Add type annotations", {"pay.py": FIXED + lines + "    note: str = order.id\n", "tests/test_log.py": "x: int = 1\n"})
    assert edit(repo, "    note: str = order.id\n", "") is None


def test_deleting_from_code_that_is_still_used_is_held_once(repo):
    commit(repo, "More", {"shop.py": "class Shop:\n    def __init__(\n        self, name\n    ):\n        self.name = name\n        self.open = True\n"})
    assert edit(repo, "        self.open = True\n", "", file="shop.py") is None  # nothing uses it
    commit(repo, "Use it", {"main.py": "from shop import Shop\nprint(Shop('a').open)\n"})
    held = edit(repo, "        self.open = True\n", "", file="shop.py")
    assert held["permissionDecision"] == "deny" and "main.py:2  print(Shop('a').open)" in held["permissionDecisionReason"]
    assert edit(repo, "        self.open = True\n", "", file="shop.py") is None
    assert edit(repo, "self.open = True", "self.open = False", "new", "shop.py") is None  # ordinary work
    (repo / "shop.py").write_text("class Shop:\n    size = 1\n    name = ''\n")
    assert edit(repo, "    size = 1\n", "", "new", "shop.py") is None  # written just now


@pytest.mark.parametrize("file, text, old, new, held", [
    ("a.py", "def area(w):\n    check(w)\n    return w\n", "    check(w)\n", "    # removed\n", True),
    ("a.py", "def area(w):\n    check(w)\n    return w\n", "    check(w)\n", "    pass\n", True),
    ("a.py", "def area(w):\n    check(w)\n    return w\n", "    check(w)\n", "    test(w)\n", False),
    ("a.py", "import os\narea = 30\n", "area = 30\n", "", True),
    ("a.py", "@cached(\n    size=3,\n)\ndef area(w):\n    return w\n", "@cached(\n    size=3,\n)\n", "", True),
    ("a.js", "export const area = (w) => {\n  check(w);\n  return w;\n};\n", "  check(w);\n", "", True),
])
def test_what_counts_as_deleting_used_code(repo, file, text, old, new, held):
    commit(repo, "More", {file: text, "b.py": "# area is handy\n"})
    assert edit(repo, old, new, "first", file) is None  # only a comment mentions it
    commit(repo, "Use it", {"b.py": "print(area)\n"})
    assert bool(edit(repo, old, new, file=file)) == held


def test_the_same_file_name_in_two_repos(repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q")
    for folder in (repo, other):
        commit(folder, "Add", {"a.py": "def area(w):\n    check(w)\n    return w\n", "b.py": "print(area)\n"})
        assert edit(folder, "    check(w)\n", "", file="a.py")


def test_rewriting_a_fix_is_told_and_deleting_it_later_is_still_held(repo):
    told = edit(repo, "    if order.paid:\n", "    if cache.lookup(order):\n")
    assert "Fix double charge" in told["additionalContext"] and "permissionDecision" not in told
    assert edit(repo, CHECK, "    send")["permissionDecision"] == "deny"
    assert edit(repo, CHECK, "    send") is None


def test_a_feature_that_closes_an_issue_is_not_a_fix(repo):
    commit(repo, "Add receipts", {"pay.py": FIXED + "\n\ndef receipt(order):\n    queue(order)\n"})
    commit(repo, "Support refunds\n\nFixes #13", {"refund.py": "def refund(order):\n    give_back(order)\n"})
    assert edit(repo, "    give_back(order)\n", "    pay_back(order)\n", file="refund.py") is None
    assert "additionalContext" in edit(repo, "    give_back(order)\n", "", file="refund.py")


def test_check_sees_every_kind_of_change(repo):
    assert guard.report(repo, "HEAD").startswith("No removed code")
    (repo / "pay.py").write_text(START, encoding="utf-8", newline="\n")
    assert "Fix double charge" in guard.report(repo, "HEAD")
    git(repo, "commit", "-qam", "Simplify")
    git(repo, "mv", "pay.py", "payments.py")
    assert "Fix double charge" in guard.report(repo, "HEAD~1")
    (repo / "payments.py").unlink()
    assert "Fix double charge" in guard.report(repo, "HEAD~1")
    with pytest.raises(why.WhyError):
        guard.report(repo, "--output=x")


def test_shell_edits_are_caught_at_the_commit(repo):
    (repo / "pay.py").write_text(START, encoding="utf-8", newline="\n")

    def shell(command):
        return guard.hook({"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": command}})

    assert shell("git status") is None and shell("echo commit") is None
    assert shell("git add . && git commit -m x")["permissionDecision"] == "deny"
    assert shell("git add . && git commit -m x") is None


@pytest.mark.parametrize("event", [b"", b"[]", b"{}", b'{"tool_name": "Edit", "tool_input": {}}'])
def test_a_problem_of_its_own_never_blocks_an_edit(event, tmp_path):
    done = subprocess.run([sys.executable, str(Path(why.__file__)), "hook"], input=event, capture_output=True, cwd=tmp_path, check=False)
    assert done.returncode == 0 and not done.stdout


def test_outside_a_repo_and_through_the_real_command(repo, tmp_path):
    (tmp_path / "loose.py").write_text("value = 12345\n")
    script = [sys.executable, str(Path(why.__file__)), "hook"]

    def ask(path, old):
        event = {"session_id": str(tmp_path), "cwd": str(tmp_path), "tool_name": "Edit",
                 "tool_input": {"file_path": str(path), "old_string": old, "new_string": ""}}
        done = subprocess.run(script, input=json.dumps(event).encode(), capture_output=True, check=True)
        return json.loads(done.stdout)["hookSpecificOutput"] if done.stdout else None

    assert ask(tmp_path / "loose.py", "value = 12345\n") is None
    answer = ask(repo / "pay.py", "    if order.paid:\n        return order.id\n")
    assert answer["hookEventName"] == "PreToolUse" and answer["permissionDecision"] == "deny"


def test_install_keeps_other_settings_and_uninstall_restores_them(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(vectors, "HOME", tmp_path / "model")
    monkeypatch.setattr(vectors, "download", lambda: None)
    monkeypatch.setattr(installer, "set_server", lambda on: True)
    mine = {"model": "opus", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}]}}
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(mine))
    installer.install()
    installer.install()  # a second time changes nothing
    now = json.loads(path.read_text())
    assert now["model"] == "opus" and len(now["hooks"]["PreToolUse"]) == 1 + len(installer.HOOKS)
    installer.uninstall()
    assert json.loads(path.read_text()) == mine
    path.write_text("{broken")
    with pytest.raises(why.WhyError):
        installer.install()
    assert path.read_text() == "{broken"

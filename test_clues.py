import subprocess
import sys

import pytest

import clues
import trial
import why

CODE = "LIMIT_SECONDS = 30\n\n\ndef pay(order):\n    if order.paid:\n        return None\n    return send(order, LIMIT_SECONDS)\n"
TEST = "from pay import pay\n\n\nclass Order:\n    paid = True\n\n\ndef test_paid_twice():\n    assert pay(Order()) is None\n"


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "repo"
    (folder / "tests").mkdir(parents=True)

    def commit(message, files, name="T"):
        for path, text in files.items():
            (folder / path).write_text(text, encoding="utf-8", newline="\n")
        for args in (["add", "."], ["-c", f"user.name={name}", "-c", f"user.email={name}@example.com", "commit", "-qm", message]):
            subprocess.run(["git", "-C", str(folder), "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args], check=True)

    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    commit("Start", {"other.py": "# The bank gives up after half a minute\nwait(LIMIT_SECONDS)\n"})
    commit("Work", {"pay.py": CODE, "tests/test_pay.py": TEST})
    commit("Talk to the new bank", {"bank.py": "from pay import pay\n\npay(1)\n"})
    commit("Not related", {"x.py": "x = 1\n"}, name="Other")
    return folder


def test_clues(repo):
    text, tests = clues.find(repo, "pay.py", 5)
    assert "tests/test_pay.py: def test_paid_twice():" in text
    assert "Talk to the new bank" in text and "Not related" not in text
    assert "bank.py:3  pay(1)" in text
    assert tests == ["tests/test_pay.py"]
    text, _ = clues.find(repo, "pay.py", 7)
    assert "A comment there: # The bank gives up after half a minute" in text
    assert "ask the user before" in clues.report(repo, "pay.py", 5)[1]


def test_clues_in_other_languages():
    for line, name in [("func (s *Server) Close() error {", "Close"), ("  pub fn open(path: &str) {", "open"), ("export async function load() {", "load"),
                       ("  def self.call(x)", "call"), ("class Order:", "Order")]:
        assert clues.enclosing([line, "      work()"], 2) == name
    assert clues.enclosing(["x = 1"], 1) == "x"
    assert clues.enclosing(["x(1)"], 1) == ""


def pytest_on(repo, *files, target="pay.py:5-6", sure=True):
    return trial.main(str(repo / target), [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *files], sure)


def test_shows_what_breaks_and_leaves_the_project_alone(repo):
    (repo / "pay.py").write_text(CODE + "\n\ndef unsaved():\n    pass\n", encoding="utf-8", newline="\n")
    before = (repo / "pay.py").read_bytes()
    assert "1 test(s) fail that passed before:\n  tests/test_pay.py::test_paid_twice" in pytest_on(repo, "tests")
    assert "doesn't prove the lines are useless" in pytest_on(repo, "tests", target="pay.py:10-11")  # not committed yet
    assert (repo / "pay.py").read_bytes() == before and not (repo / "__pycache__").exists()


def test_says_when_the_tests_say_nothing(repo):
    (repo / "tests" / "test_x.py").write_text("def test_x():\n    pass\n")
    subprocess.run(["git", "-C", str(repo), "add", "-N", "."], check=True)
    assert "don't notice when all of pay.py is broken" in pytest_on(repo, "tests/test_x.py")
    assert "already fail" in pytest_on(repo, "tests/missing.py")


def test_never_runs_without_a_yes(repo, monkeypatch):
    monkeypatch.setattr(trial, "without", lambda *args: "ran")
    for answer in (lambda _: "", lambda _: "n", lambda _: next(iter(()), None) or (_ for _ in ()).throw(EOFError)):
        monkeypatch.setattr("builtins.input", answer)
        with pytest.raises(why.WhyError, match="Nothing was run"):
            pytest_on(repo, sure=False)
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert pytest_on(repo, sure=False) == pytest_on(repo) == "ran"


def test_rejects_half_a_statement(repo):
    with pytest.raises(why.WhyError, match="whole statement"):
        pytest_on(repo, target="pay.py:5")
    with pytest.raises(why.WhyError, match="has 7 lines"):
        pytest_on(repo, target="pay.py:9")

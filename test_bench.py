import json
import subprocess

import pytest

import bench
import eval as retrieval
import finding
import vectors
import why


@pytest.fixture
def repo(tmp_path, monkeypatch):
    folder = tmp_path / "small"
    folder.mkdir()
    (folder / "app.py").write_text("WAIT = 30\n")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "Wait longer"]):
        subprocess.run(["git", "-C", str(folder), *args], check=True)
    monkeypatch.setattr(vectors, "HOME", tmp_path / "no-model")
    monkeypatch.setattr(vectors, "MODEL", "")
    monkeypatch.setattr(vectors, "download", lambda: None)
    monkeypatch.setattr(bench, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(retrieval, "clone", lambda projects: None)
    return folder


def test_grade(repo):
    sha = why.git(repo, "rev-parse", "HEAD").strip()
    assert finding.grade(repo, f"I looked at 1234567.\nCOMMITS: deadbeef, {sha[:8]}", {sha}) == ([sha], 1)
    assert finding.grade(repo, f"It is {sha}", {sha}) == ([], None)


def test_chat_model_uses_tools_and_goes_on_after_a_stop(repo, monkeypatch):
    sha = why.git(repo, "rev-parse", "HEAD").strip()
    asked = []

    def ollama(path, body, timeout=0):
        if path == "show":
            return {"capabilities": ["completion", "tools"], "details": {"parameter_size": "8B", "quantization_level": "Q4"}}
        asked.append(body)
        texts = [m["content"] for m in body["messages"] if m["role"] == "tool"]
        steps = [("search_history", {"query": "wait"}), ("no_such_tool", {}), ("show_commit", {"sha": "zz"}), ("why_line", {"file": "app.py", "line": "1"})]
        if len(texts) < len(steps):
            name, args = steps[len(texts)]
            return {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}}
        assert "Wait longer" in texts[0] and "no tool" in texts[1] and "not a commit id" in texts[2] and "WAIT = 30" in texts[3]
        return {"message": {"role": "assistant", "content": f"COMMITS: {sha[:10]}"}}

    monkeypatch.setattr(bench, "ollama", ollama)
    monkeypatch.setattr(finding, "SCORED", ["small"])
    monkeypatch.setattr(finding, "cases", lambda name: [("Why so slow?", {sha}), ("Other?", {"x"})])
    monkeypatch.setattr(bench, "PROJECTS", {"small": type("P", (), {"repo": repo, "name": "small"})})
    bench.main("some/model:8b", 1)
    path = bench.RESULTS / "some-model-8b.json"
    assert json.loads(path.read_text())["scores"] == {"kind": "chat", "complete": False, "questions": 1, "first right": 1.0, "right in 3": 1.0}
    before = len(asked)
    bench.main("some/model:8b", None)
    assert len(asked) == before + 5  # only the second question
    saved = json.loads(path.read_text())
    assert saved["scores"]["complete"] and saved["scores"]["first right"] == 0.5
    assert str(repo.parent) not in path.read_text()  # nothing about this computer


def test_a_model_that_never_stops_searching_is_stopped(repo, monkeypatch):
    calls = [{"function": {"name": "find_code", "arguments": {"words": "WAIT"}}}] * 7
    monkeypatch.setattr(bench, "ollama", lambda path, body, timeout=0: {"message": {"role": "assistant", "content": "COMMITS: none", "tool_calls": calls}})
    text, used = bench.answer("m", repo, "?")
    assert text == "COMMITS: none" and used == 35


def test_refuses_a_model_that_cannot_do_either(repo, monkeypatch):
    monkeypatch.setattr(bench, "ollama", lambda *args: {"capabilities": ["completion"]})
    with pytest.raises(why.WhyError, match="can't use it"):
        bench.main("m", None)

import json

import pytest

import answers
import why


def test_kappa():
    pairs = [(True, True)] * 20 + [(True, False)] * 5 + [(False, True)] * 10 + [(False, False)] * 15
    assert answers.kappa(pairs) == pytest.approx(0.4)  # the worked example on Wikipedia
    assert answers.kappa([(True, True)] * 5) is None


def test_verdict_rejects_anything_but_booleans():
    good = 'Sure: {"explanation": "ok", "grounded": true, "reason": false, "explained": true}'
    assert answers.verdict(good) == {"grounded": True, "reason": False, "explained": True, "explanation": "ok"}
    for bad in ("no json", '{"grounded": "yes", "reason": true}', '{"grounded": true}', "{broken}"):
        with pytest.raises(answers.BadFormat):
            answers.verdict(bad)


def test_whole_flow(tmp_path, monkeypatch, capsys):
    """A stand-in for Claude: one judge spots the invented reason, the other passes everything."""
    monkeypatch.setattr(answers, "DATA", tmp_path)
    monkeypatch.setattr(answers, "JUDGES", ["sharp", "kind"])
    monkeypatch.setattr(answers, "REPO", tmp_path / "flask")
    monkeypatch.setattr(answers, "evidence", lambda q, a: "evidence")

    def git(repo, *args):
        if args[0] == "log":
            return "ddddddd1"
        if "bad" in args[2]:
            raise why.WhyError("no such commit")
        return ""

    monkeypatch.setattr(why, "git", git)
    answers.write("questions", {f"{f}.py:{n}": {"file": f"{f}.py", "line": n, "history": "rich", "code": "x"}
                                for f in "ab" for n in (1, 2, 3)})

    def claude(prompt, model, *flags):
        if model == answers.ANSWER_MODEL:
            return "Added in abc1234 and bad1234." if "line 1 of a.py" in prompt else "Added in abc1234."
        caught = model == "sharp" and answers.INVENTED in prompt
        return json.dumps({"explanation": "", "grounded": not caught, "reason": True, "explained": True})

    monkeypatch.setattr(answers, "claude", claude)
    answers.main(["ask", "2"])
    answers.main(["ask"])
    assert answers.read("answers")["a.py:1"]["missing"] == ["bad1234"]
    answers.main(["judge"])
    planted = [m for m in answers.read("judged").values() if m["planted"]]
    assert len(planted) == 12 and len(answers.read("judged")) == 36  # 12 for the answers from git only
    capsys.readouterr()
    answers.main(["score"])
    out = capsys.readouterr().out
    assert "6 answers, 6 cite a commit, 1 cite one that doesn't exist" in out
    assert "| sharp, rich history, git only | 6/6 | 6/6 | 6/6 |" in out
    assert "| sharp | 2/2 | 0/2 | 0/2 |" in out
    assert "| kind | 0/2 | 0/2 | 0/2 |" in out

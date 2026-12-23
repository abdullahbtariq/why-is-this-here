import subprocess

import pytest

import eval as evaluation


def test_sign_test():
    assert evaluation.sign_test(8, 2) == pytest.approx(0.109, abs=0.001)
    assert evaluation.sign_test(3, 3) == evaluation.sign_test(0, 0) == 1


def test_changelog_entries_find_their_commits(tmp_path, monkeypatch):
    """Issue numbers must lead to the right commits, but never stay in the query."""
    monkeypatch.setattr(evaluation, "ROOT", tmp_path)
    repo = tmp_path / "demo"
    git = ["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    # Some projects have "merge" commits with a single parent.
    for message in ("Start", "Merge pull request #12 from x/y", "Something else"):
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", message], check=True)
    (repo / "NEWS.md").write_text(
        "- Retry slow calls. ([#12](https://github.com/a/b/issues/12))\n- No number here.\n", encoding="utf-8")
    project = evaluation.Project("demo", "", "HEAD", "NEWS.md", r"#(\d+)\b")
    (query, answers), = evaluation.search_cases(project, None)
    assert "Retry slow calls." in query and "12" not in query
    assert answers == {subprocess.check_output([*git, "rev-parse", "HEAD^"], text=True).strip()}

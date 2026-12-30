"""See what breaks without some lines: take them out in a throwaway copy and run the project's tests there.

This runs the project's own code, so it asks first. A test that fails shows what the lines do. No failing test proves nothing.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

import why

LIMIT = 600  # seconds for each of the three test runs
FAILED = re.compile(r"^(?:FAILED|ERROR) (\S+)|^\s*--- FAIL: (\S+)|^test (\S+) \.\.\. FAILED|^\s*(?:✕|✗|×) (.+)$", re.MULTILINE)


def run_tests(command: list[str], folder: Path) -> tuple[int, set[str], str]:
    """Exit code, names of failed tests where the format is known, and the end of the output."""
    # Python would otherwise import an installed copy of the project, where the lines are still there.
    paths = [str(folder), str(folder / "src"), os.environ.get("PYTHONPATH", "")]
    env = os.environ | {"PYTHONPATH": os.pathsep.join(filter(None, paths)), "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        done = subprocess.run(command, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=LIMIT, check=False)
    except subprocess.TimeoutExpired as e:
        raise why.WhyError(f"the tests took longer than {LIMIT // 60} minutes. Choose fewer") from e
    except OSError as e:
        raise why.WhyError(f"could not run {command[0]}: {e}") from e
    text = done.stdout.decode("utf-8", "replace")
    return done.returncode, {next(filter(None, m)) for m in FAILED.findall(text)}, "\n".join(text.strip().splitlines()[-15:])


def copy(repo: Path, to: Path) -> None:
    """The last commit plus changes to tracked files. The user's folder stays untouched."""
    why.git(repo, "clone", "-q", "--shared", str(repo), str(to))
    changes = subprocess.run(["git", "-C", str(repo), "diff", "HEAD", "--binary", "--no-ext-diff", "--no-textconv"], capture_output=True, check=True).stdout
    if changes:
        subprocess.run(["git", "-C", str(to), "apply", "--whitespace=nowarn"], input=changes, capture_output=True, check=True)


def without(repo: Path, file: str, first: int, last: int, command: list[str]) -> str:
    lines = (repo / file).read_bytes().splitlines(keepends=True)
    if not 1 <= first <= last <= len(lines):
        raise why.WhyError(f"{file} has {len(lines)} lines")
    left = b"".join(lines[:first - 1] + lines[last:])
    if file.endswith(".py"):
        try:
            compile(left, file, "exec")
        except (SyntaxError, ValueError) as e:
            raise why.WhyError(f"without these lines, {file} isn't valid Python ({e}). Give the whole statement, such as {file}:10-12") from e
    if found := shutil.which(command[0]):  # for example a .venv in the repo, which the copy doesn't have
        command = [os.path.abspath(found), *command[1:]]
    folder = Path(tempfile.mkdtemp(prefix="why-"))
    try:
        there = folder / "copy"
        try:
            copy(repo, there)
        except subprocess.CalledProcessError as e:
            raise why.WhyError(f"could not copy the project: {e.stderr.decode('utf-8', 'replace').strip()}") from e
        target = there / file
        if not target.resolve().is_relative_to(there.resolve()) or not target.is_file():
            raise why.WhyError(f"{file} isn't a tracked file inside this repo")
        whole = target.read_bytes()
        code, before, text = run_tests(command, there)
        if code and not before:
            return f"The tests already fail with the lines in place, so this says nothing about them:\n\n{text}"
        target.write_bytes(b"}}} this file is broken on purpose (((\n" + whole)
        control, _, _ = run_tests(command, there)
        if control == code:
            return f"These tests don't notice when all of {file} is broken, so they don't use the file in this copy. Choose others."
        target.write_bytes(left)
        after, broke, text = run_tests(command, there)
    finally:
        shutil.rmtree(folder, onerror=lambda delete, path, _: (os.chmod(path, stat.S_IWRITE), delete(path)))  # git's files are read-only
    if new := sorted(broke - before):
        return f"Without {file}:{first}-{last}, {len(new)} test(s) fail that passed before:\n" + "\n".join(f"  {n}" for n in new[:20]) + f"\n\n{text}"
    if after != code:
        return f"Without {file}:{first}-{last}, the tests fail. They passed before:\n\n{text}"
    return (f"These tests don't notice that {file}:{first}-{last} is gone. That doesn't prove the lines are useless: "
            "it may mean that nobody tests for them.")


def main(target: str, command: list[str], sure: bool) -> str:
    found = re.fullmatch(r"(.+?):(\d+)(?:-(\d+))?", target)
    if not found or not Path(found[1]).is_file():
        raise why.WhyError(f"no such lines: {target}. Use path/to/file.py:42 or path/to/file.py:42-45")
    path, first = Path(found[1]).resolve(), int(found[2])
    repo = why.repo_root(path.parent)
    file = path.relative_to(repo.resolve()).as_posix()
    if not sure:
        print(f"This runs {' '.join(command)!r} three times in a temporary copy of {repo.name}. It is the project's own code, with your rights.")
        try:
            answer = input("Run it? [y/N] ")
        except EOFError:  # nobody is there to answer, for example when Claude started it
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            raise why.WhyError("\nNothing was run. If the user agrees, add --yes before the --")
    return without(repo, file, first, int(found[3] or first), command)

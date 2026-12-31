"""Set the tool up for Claude Code in every repo at once, or take it out again."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import vectors
import why

SCRIPT = Path(why.__file__).resolve().as_posix()
PYTHON = Path(sys.executable).as_posix()
RUN = {"type": "command", "command": f'"{PYTHON}" "{SCRIPT}" hook', "timeout": 20}
# With "if", Claude Code itself skips other shell commands, so they don't get slower.
HOOKS = [{"matcher": "Edit|Write", "hooks": [RUN]},
         *({"matcher": shell, "hooks": [{**RUN, "if": f"{shell}(git commit *)"}]} for shell in ("Bash", "PowerShell"))]


def settings_file() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"


def ours(entry: dict) -> bool:
    return any(str(h.get("command", "")).endswith('/why.py" hook') for h in entry.get("hooks", []))


def set_hook(on: bool) -> None:
    """Add or remove our hook, and leave everything else in the settings as it is."""
    path = settings_file()
    try:
        settings = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        before = settings.get("hooks", {}).get("PreToolUse", [])
        others = [entry for entry in before if not ours(entry)]
    except (ValueError, AttributeError) as e:
        raise why.WhyError(f"{path} can't be read as settings, so it was left alone ({e})") from e
    if not on and others == before:
        return
    settings.setdefault("hooks", {})["PreToolUse"] = others + HOOKS * on
    if not settings["hooks"]["PreToolUse"]:
        del settings["hooks"]["PreToolUse"]
    if not settings["hooks"]:
        del settings["hooks"]
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name("settings.json.why-tmp")
    partial.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    partial.replace(path)


def set_server(on: bool) -> bool:
    """Register the search tools with Claude Code, for all projects of this user."""
    claude = shutil.which("claude")
    if not claude:
        return False
    remove = [claude, "mcp", "remove", "--scope", "user", "why"]
    subprocess.run(remove, check=False, capture_output=True, stdin=subprocess.DEVNULL)  # also when adding: an old path must go
    if not on:
        return True
    add = [claude, "mcp", "add", "--scope", "user", "why", "--", PYTHON, SCRIPT, "mcp"]
    return subprocess.run(add, check=False, capture_output=True, stdin=subprocess.DEVNULL).returncode == 0


def install() -> None:
    if not vectors.installed():
        print("Downloading the search model (33 MB), which can take a few minutes ...", flush=True)
    try:
        vectors.download()
        print("Search by meaning: ready")
    except OSError as e:
        print(f"Search by meaning: the model could not be downloaded ({e}). Search uses words only until you run this again.")
    set_hook(True)
    print(f"Warning before Claude removes code that matters: on, in {settings_file()}")
    if set_server(True):
        print("Search tools for Claude Code: on, in every repo")
    else:
        print(f'Search tools: `claude` could not add them. Add an MCP server with this command: "{PYTHON}" "{SCRIPT}" mcp')
    print("Restart Claude Code to use it. `uninstall` takes all of this out again.")


def uninstall() -> None:
    set_hook(False)
    set_server(False)
    for name in vectors.FILES:
        (vectors.HOME / name).unlink(missing_ok=True)
    print("Removed the hook, the search tools and the downloaded model. Indexes stay in each repo's .git/why folder.")

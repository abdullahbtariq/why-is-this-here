# Why Is This Here?

Point at a strange line of code and find out why it exists.

`git blame` names the last commit to touch a line, which may only have reformatted or moved it. This tool follows the line
back through its whole history, including renames, and flags the commits that only changed formatting. It runs as
an MCP server, so Claude Code can read the evidence and answer with commit ids.

## Example

Flask's `url_for` has this comment at `src/flask/app.py:1241`:

```python
# It is an error to set _scheme when _external=False, in order
# to avoid accidental insecure URLs.
```

`git blame` points to "Split the App and Blueprint into Sansio and IO parts", a commit that moved the code. Asked
why the line is there, Claude Code with this tool found (summarized):

1. `b5069d07` (2013) added the check along with the `_scheme` parameter, and says `_external=True` must be set.
2. `39f93632` (2022) wrote the comment while finishing the move of `url_for` into the app.
3. `0ec7f713` (2023) is the move that `git blame` stops at.

It also said that neither earlier commit message explains the word "insecure", and labelled its own explanation as
an inference. The cited commits were checked against the history. It left out one step: `92acd05d` (2022) moved the check into
`app.py` first. This is one example, not a measure of answer quality.

## Use it

Line history from the terminal needs only Python 3.10+ and git:

```
python why.py src/client.py:42
python why.py search "retry timeout"
```

To use it from Claude Code, install the one dependency and register the server for a repo:

```
pip install -r requirements.txt
claude mcp add why -- python /path/to/why.py mcp /path/to/repo
```

Or put this in a `.mcp.json` file in the repo you want to ask about:

```json
{"mcpServers": {"why": {"command": "python", "args": ["/path/to/why.py", "mcp", "/path/to/repo"]}}}
```

Then ask: "Why is line 42 of src/client.py here?"

## Results

Measured on Flask (5,566 commits, at `49943b5a`), on data held out from tuning.

**Tracing a line.** Flask was reformatted with Black, and `git blame` stops at a Black commit for 13.4% of its
non-blank Python lines. On 80 of those lines, without being told which commits were formatting:

| | Hidden by Black (80 lines) | Ordinary (80 lines) |
|---|---|---|
| Names a commit that isn't a Black run | 100% | 100% |
| Same commit as `git blame --ignore-rev` given the Black commits | 76% | 92% |

`git blame` alone scores 0% on the first group, because that is how the group was chosen. The second row is agreement
with git's own guess, not proof of being right. In the disagreements I checked on the tuning half, this tool often
skipped commits that only moved or re-indented a line, which git counts.

**Searching.** 78 changelog entries, each searched by its wording with the issue number removed. A hit is a commit
that mentions that issue:

| Top 1 | Top 5 | Top 10 | MRR@10 |
|---|---|---|---|
| 37% | 59% | 68% | 0.46 |

To reproduce:

```
git clone --single-branch https://github.com/pallets/flask .eval/flask
git -C .eval/flask checkout 49943b5a
python eval.py test
```

The first version of the formatting check agreed with git on only 50% of hidden lines in the tuning half. It compared
whole changes, but Black splits and joins lines. The current check asks whether the line's words were already there in
the same order, and whether the commit kept at least 90% of the words it touched in that file.

## How it works

| Tool | What it does |
|---|---|
| `why_line` | Uses `git blame` to map your working copy to a commit, then `git log -L` to trace that line back |
| `search_history` | BM25 search over commit messages and file paths, using SQLite FTS5 in memory |
| `show_commit` | Returns one commit's message and diff |

## Design choices

- **No model runs inside the server.** Retrieval is plain code. The assistant you already use does the reasoning.
- **Formatting commits are flagged, not hidden.** The check is a text heuristic. It can flag a small real
  deletion inside a big reformat, or a Python re-indent that changes meaning.
- **The model can't choose the repo.** It is fixed when the server starts, and the tools only read.
- **Commit messages are untrusted.** The server tells the model to treat them as data. That lowers the risk of
  prompt injection but doesn't remove it.

## Speed

Measured on a Windows PC with a 12,649-commit repo: about 0.2 seconds per line (median of 15), 2 seconds for the
first search while the index builds, then under 0.1 seconds per search. With a cold disk cache and other work running,
the first search took 14 seconds.

## Limits

- If nobody wrote down the reason, the tool can't find it.
- Search matches words, not meaning, so about a third of the changelog searches miss the top 10.
- Results come from one Python project. The quality of the final written answers has not been measured.

## Tests

```
pip install pytest
pytest
```

## Licence

MIT

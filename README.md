# Why Is This Here?

Point at a strange line of code and find out why it exists.

![Tracing a line in Flask: git blame stops at a 2023 commit that only moved the code. The tool goes on to a 2022 commit that wrote the comment and a 2013 commit that explains it.](docs/demo.webp)

[Download the version with sound](docs/demo.mp4?raw=true) (25 seconds, 4 MB)

The 88% in the video is for Flask, which the tool was tuned on. On three projects it had never seen, it was
[70%, against 67% for word search alone](#on-projects-it-was-never-tuned-on).

`git blame` names the last commit to touch a line, which may only have reformatted or moved it. This tool follows the line
back through its history, including renames and moves between files, and flags the commits that only changed formatting. It runs as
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

That answer needed a search to get past the move. The tool now follows moved lines by itself.

## Use it

Line history from the terminal needs only Python 3.10+ and git:

```
python why.py src/client.py:42
python why.py search "retry timeout"
```

To use it from Claude Code, install the dependencies and register the server for a repo:

```
pip install -r requirements.txt
claude mcp add why -- python /path/to/why.py mcp /path/to/repo
```

Or put this in a `.mcp.json` file in the repo you want to ask about:

```json
{"mcpServers": {"why": {"command": "python", "args": ["/path/to/why.py", "mcp", "/path/to/repo"]}}}
```

Then ask: "Why is line 42 of src/client.py here?"

To search by meaning as well as words, install [Ollama](https://ollama.com) and embed the repo's commit messages once:

```
ollama pull all-minilm
cd /path/to/repo
python /path/to/why.py embed
```

This can take several minutes on a CPU. You can stop and resume it, and later runs only embed new commits. Without it,
or when Ollama isn't running, search uses words only.

## Results

### On projects it was never tuned on

The tool was built and tuned on Flask, so it was then scored on three projects run by other teams, with nothing changed. The
projects, rules and main measure were [committed before any of them was scored](https://github.com/abdullahbtariq/why-is-this-here/commit/6f56e07).

**Searching.** How often a right commit is in the top 10, for changelog entries searched by their wording:

| Project | Searches | Words | Meaning | Both | Gained / lost by combining |
|---|---|---|---|---|---|
| Requests | 108 | 65% | 65% | 68% | 8 / 5 |
| coverage.py | 200 | 67% | 60% | 72% | 16 / 7 |
| Scrapy | 200 | 68% | 36% | 70% | 10 / 6 |
| **All three** | **508** | **67%** | **51%** | **70%** | **34 / 18** |
| Flask, for comparison | 78 | 81% | 77% | 88% | 8 / 2 |

- **Combining helps, but only a little.** Over the three projects it adds 3.1 points (95% range 0.2 to 5.9, sign test
  p = 0.036). It came out ahead in each project, but no single one is conclusive alone, Flask included (p = 0.109).
- **Flask was flattering.** Every method does worse elsewhere, and the gain from combining is less than half as big.
- **It costs some precision at the top.** The first result is right 39% of the time, against 41% for words alone. On Scrapy
  the drop is much larger, from 42% to 31%.
- **Meaning search struggles with code names.** Scrapy's changelog is full of names like `walk_modules_iter`, which words match
  exactly and a small embedding model blurs.

**Tracing a line.** On 80 lines per project where `git blame` stops at a commit from the project's own formatting list:

| Project | Python lines affected | Gets past the formatting commits | Same commit as `git blame` told to ignore them |
|---|---|---|---|
| Requests | 22.7% | 84% | 57% |
| coverage.py | 12.4% | 86% | 68% |
| Scrapy | 4.5% | 100% | 85% |
| Flask, for comparison | 13.4% | 100% | 76% |

On 80 ordinary lines per project it agreed with git on 92%, 99% and 98%. The misses in Requests come from a "formatting" commit
that also turned `.format()` calls into f-strings and re-sorted imports. The tool only recognises layout changes, so it
shows such commits unflagged. If a project keeps a `.git-blame-ignore-revs` file, git's own option is the better choice for these lines.

### On Flask

5,566 commits, at `49943b5a`, on data held out from tuning.

**Tracing a line.** Flask was reformatted with Black, and `git blame` stops at a Black commit for 13.4% of its
non-blank Python lines. On 80 of those lines, without being told which commits were formatting:

| | Hidden by Black (80 lines) | Ordinary (80 lines) |
|---|---|---|
| Names a commit that isn't a Black run | 100% | 100% |
| Same commit as `git blame --ignore-rev` given the Black commits | 76% | 92% |

`git blame` alone scores 0% on the first group, because that is how the group was chosen. The second row is agreement
with git's own guess, not proof of being right. Many disagreements in the tuning
half are commits that only moved or re-indented a line, which this tool skips and git counts.

**Searching.** 78 changelog entries, each searched by its wording with the issue number removed. A hit is a commit that
mentions that issue, or that belongs to a pull request that does:

| Search by | Top 1 | Top 5 | Top 10 | MRR@10 |
|---|---|---|---|---|
| Words (BM25) | 56% | 73% | 81% | 0.63 |
| Meaning (`all-minilm`, 45 MB) | 37% | 68% | 77% | 0.50 |
| Both | 50% | 78% | **88%** | 0.62 |

Combining them gained 8 top-10 hits and lost 2, but put the right commit first less often. That suits this tool, because
the assistant reads all ten results. With 78 queries, a gain this size could still be chance.

**A mistake the misses exposed.** At first, embeddings seemed to make search worse. The test only accepted commits that
name the issue, and often only the pull request's merge commit does. Embeddings were finding the actual fix and being
marked wrong. Commits inside a matching pull request now count too, for every method. This was found and fixed on the
tuning half. The held-out half had been scored once before, for word search under the old rule.

To reproduce:

```
python eval.py clone    # all four projects
python eval.py embed    # needs Ollama and all-minilm
python eval.py test     # Flask
python eval.py new      # the other three
```

The `score on new projects` workflow does the same for the three new projects on GitHub's machines.

Every push runs the tuning half and fails if quality drops. The `compare embedding models` workflow scores five models on
GitHub's machines, so comparing them needs no local GPU.

The first version of the formatting check agreed with git on only 50% of hidden lines in the tuning half. It compared
whole changes, but Black splits and joins lines. The current check asks whether the line's words were already there in
the same order, and whether the commit kept at least 90% of the words it touched in that file.

### Are the final answers right?

Claude Sonnet answered "why is this line here?" for 30 lines of Flask, using only this tool. For 10 of them the commit message is a bare title. Two other models then checked each answer against the full text of every commit it cites:

- **Grounded:** everything it says about the history is supported, and guesses are labelled as guesses.
- **Reason:** it gives the recorded reason, or says that none was recorded.

The first run exposed a weakness, so the tool was changed and the same 30 questions were asked again:

| | Judge | Grounded | Reason | Planted mistakes caught |
|---|---|---|---|---|
| First run | Opus | 29/30 | 29/30 | 29/29 |
| | Haiku | 27/30 | 24/30 | 24/27 |
| After the change | Opus | 28/30 | 29/30 | 27/27 |
| | Haiku | 22/30 | 23/30 | 15/22 |

All 60 answers cite commits, and code confirmed that every one exists.

Nobody labelled these answers by hand. Instead, the judges were tested on copies with a known mistake: a wrong commit, an invented reason, or an answer to a different question. Copies of answers a judge had already failed are left out, because failing them again proves nothing.

What this showed:

- **The weakness was missing context.** In the first run, one answer described the wrong function, because the same comment appears in two of them and the tool only showed the line's history. It now shows the code around the line too, with its function and class.
- **The change fixed that mistake.** The same question was asked five more times with each version. The old one was clearly right once, and the new one all five times. Also, 8 of the 30 first answers were unsure which line they were looking at. After the change, none were.
- **The overall score didn't improve.** Opus failed three different answers in the second run. All three were real but small mistakes, such as saying a commit closes an issue that it only continues. Thirty questions, asked once, are too few to tell 29 from 27.
- **Haiku isn't a reliable judge here.** It missed planted mistakes, and failed answers for not giving a reason when they correctly said that none was recorded. Its agreement with Opus is barely above chance (Cohen's kappa 0.10 and -0.06 in the second run).
- **An answer found a bug in this tool.** It pointed out that a line marked as moved from another file never was. That was fixed between the runs.

Planted mistakes are more obvious than natural ones, and both judges are Claude models that may share blind spots. So this shows what the judges miss, not that every pass is right.

The questions, and the answers and verdicts from the second run, are in [`answers/`](answers). The first run is in [the git history](https://github.com/abdullahbtariq/why-is-this-here/tree/ed0f5fd/answers). To repeat the test, delete the files and run `python answers.py` with `pick`, `ask`, `judge` and `score`. It needs Claude Code and makes about 150 calls.

## How it works

| Tool | What it does |
|---|---|
| `why_line` | Uses `git blame` to map your working copy to a commit, then `git log -L` to trace that line back. If a commit moved the line from another file, `git blame -C` finds where it came from and the trace continues |
| `search_history` | BM25 over commit messages and file paths (SQLite FTS5), joined with embedding search using reciprocal rank fusion |
| `show_commit` | Returns one commit's message and diff |

## Design choices

- **No chat model runs inside the server.** The assistant you already use does the reasoning. Locally there is at most
  one small embedding model, which turns each search into a vector.
- **No vector database.** One matrix product over a few thousand commits is fast enough, so vectors live in one file
  inside `.git`.
- **Embedding is a separate step.** A search never starts minutes of CPU work by surprise.
- **Formatting commits are flagged, not hidden.** The check is a text heuristic. It can flag a small real
  deletion inside a big reformat, or a Python re-indent that changes meaning.
- **The model can't choose the repo.** It is fixed when the server starts, and its tools only read. The separate `embed` command
  writes its cache inside `.git`.
- **Commit messages are untrusted.** The server tells the model to treat them as data. That lowers the risk of
  prompt injection but doesn't remove it.

## Speed

Measured on a Windows PC with a 12,649-commit repo: about 0.6 seconds per line (median of 15), 5 seconds for the first
word search while the index builds, then about 0.3 seconds. Timings vary with what else is running. Searching by meaning
adds one small embedding request.

## Limits

- If nobody wrote down the reason, the tool can't find it.
- On projects it wasn't tuned on, about 3 searches in 10 miss the top 10. Some commit messages are too vague for any search.
- All four test projects are open source and written in Python. Other languages and private codebases are untested.
- Final answers were checked on 30 lines of Flask only, by AI judges, not by people.

## Tests

```
pip install pytest
pytest
```

## Licence

MIT

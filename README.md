# Why Is This Here?

Point at a strange line of code and find out why it exists.

![Tracing a line in Flask: git blame stops at a 2023 commit that only moved the code. The tool goes on to a 2022 commit that wrote the comment and a 2013 commit that explains it.](docs/demo.webp)

[Download the version with sound](docs/demo.mp4?raw=true) (25 seconds, 4 MB)

The 88% in the video is an early result on Flask, which the tool was tuned on. The current version finds the right commit in
its top 10 for [84% of searches on three projects it had never seen, without any AI model](#results), and 87% with a small one.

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

Line history from the terminal needs only Python 3.10+ and git 2.31+:

```
python why.py src/client.py:42
python why.py search "retry timeout"
```

The first search reads the whole code history, which can take half a minute on a large repo.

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

### Finding the right commit

Each search is a changelog entry with its issue number removed. A hit is a commit that mentions that issue, or that belongs to a
pull request that does. These are 600 searches on aiohttp, pip and pytest, 200 each. The settings were
[locked in a commit](https://github.com/abdullahbtariq/why-is-this-here/commit/8877f0f) before any of the three was scored, and they were scored once.

| Search by | Needs a model | Top 1 | Top 5 | Top 10 | MRR@10 |
|---|---|---|---|---|---|
| Commit messages | No | 50% | 69% | 75% | 0.58 |
| **Messages and changed code** | **No** | **65%** | **82%** | **84%** | **0.72** |
| Meaning (`all-minilm`, 45 MB) | Yes | 44% | 60% | 67% | 0.51 |
| Messages and meaning, as in the first version | Yes | 55% | 71% | 76% | 0.62 |
| All three | Yes | 62% | 82% | 87% | 0.70 |

- **Searching the code helped most, and needs no model.** It gained 66 top-10 hits and lost 10: 9.3 points (95% range 6.5 to
  12.0). It helped on every project: aiohttp 72% to 84%, pip 77% to 84%, pytest 77% to 85%.
- **Meaning search now adds little.** It is worth another 2.3 points in the top 10 (95% range 1.0 to 3.8), but the first result
  is right less often. If you can't run a model, you lose very little.

**Why code.** The first version only searched messages. In an earlier round, 66% to 86% of commits were a title and nothing else, so
there was often little to find. Function and setting names are in the change itself.

**A trap avoided.** Commits often add their own changelog entry, which is also the test question. Indexing every file would
have let the search find the question itself, so only source files are indexed. Of the 66 gains, 6 share a run of six words
with the code, mostly from documentation inside it. Without them the gain would still be about 8 points.

### How it got there

The first version was tuned on Flask, where combining words and meaning found 88% in the top 10, against 81% for words alone. On
three projects it had never seen, [chosen before scoring them](https://github.com/abdullahbtariq/why-is-this-here/commit/6f56e07), the gain mostly disappeared:

| Project | Searches | Words | Meaning | Both |
|---|---|---|---|---|
| Flask, held-out half | 78 | 81% | 77% | 88% |
| Requests | 108 | 65% | 65% | 68% |
| coverage.py | 200 | 67% | 60% | 72% |
| Scrapy | 200 | 68% | 36% | 70% |

Those three projects were then used to design the code search, so they no longer count as unseen. That is why the results above
use three others.

### Tracing a line

`git blame` often stops at a commit that only reformatted the code. On 80 such lines per project, without being told which
commits were formatting:

| Project | Python lines affected | Gets past the formatting commits | Same commit as `git blame` told to ignore them |
|---|---|---|---|
| Flask | 13.4% | 100% | 76% |
| Requests | 22.7% | 84% | 57% |
| coverage.py | 12.4% | 86% | 68% |
| Scrapy | 4.5% | 100% | 85% |
| aiohttp | 9.3% | 98% | 71% |
| pip | 4.3% | 96% | 82% |
| pytest | 4.5% | 72% | 54% |

`git blame` alone scores 0% in the third column, because that is how the lines were chosen. The last column is agreement with git's
own guess, not proof of being right. On 80 ordinary lines per project, the two agree on 92% to 99%.

The tool only recognises layout changes. Some "formatting" commits do more: the one in Requests also turned `.format()` calls into
f-strings and re-sorted imports, and most of the misses there come from that. If a project keeps a
`.git-blame-ignore-revs` file, git's own option is the better choice for these lines.

### Repeating the tests

```
python eval.py clone aiohttp pip pytest
python eval.py embed aiohttp pip pytest    # needs Ollama and all-minilm
python eval.py new
```

The `benchmark` workflow does the same on GitHub's machines, so it needs neither a fast computer nor a paid API. The numbers
for the first version come from [`96034be`](https://github.com/abdullahbtariq/why-is-this-here/tree/96034be). Every push runs the tuning half of Flask and fails if quality
drops.

### Are the final answers right?

Claude Sonnet answered "why is this line here?" for 30 lines of Flask, using only this tool, before it could search code. For 10 of them the commit message is a bare title. Two other models then checked each answer against the full text of every commit it cites:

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
| `search_history` | BM25 over commit messages, file paths and the words on changed lines of code (SQLite FTS5). If embeddings exist, reciprocal rank fusion adds search by meaning |
| `show_commit` | Returns one commit's message and diff |

## Design choices

- **No chat model runs inside the server.** The assistant you already use does the reasoning. Locally there is at most
  one small embedding model, which turns each search into a vector.
- **No vector database.** One matrix product over a few thousand commits is fast enough, so vectors live in one file
  inside `.git`.
- **Embedding is a separate step.** It can take minutes of CPU work, so a search never starts it by surprise.
- **Up to 300 code words per commit.** Otherwise huge commits match everything. Only the newest 20,000 commits have their code
  indexed, which bounds the first search.
- **Formatting commits are flagged, not hidden.** The check is a text heuristic. It can flag a small real
  deletion inside a big reformat, or a Python re-indent that changes meaning.
- **The model can't choose the repo.** It is fixed when the server starts, and its tools only read your files and history. Search
  and the separate `embed` command save their indexes in `.git/why`.
- **Commit messages are untrusted.** The server tells the model to treat them as data. That lowers the risk of
  prompt injection but doesn't remove it.

## Speed

Measured on a Windows PC. Tracing a line takes about 0.6 seconds (median of 15, on a repo with 12,649 commits). The first search
on Scrapy (11,795 commits) took 32 seconds, because it reads every code change once. That is saved, so in later sessions the first
search took about 3 seconds. Timings vary with what else is running.

## Limits

- If nobody wrote down the reason, the tool can't find it.
- A shallow clone lacks the older commits, so the real origin of a line may be missing. The tool warns when that is the case.
- On projects it wasn't tuned on, about 1 search in 6 misses the top 10 without a model, and 1 in 8 with one.
- All seven test projects are open source and written in Python. Other languages and private codebases are untested.
- Final answers were checked on 30 lines of Flask only, by AI judges, not by people.

## Tests

```
pip install pytest
pytest
```

## Licence

MIT

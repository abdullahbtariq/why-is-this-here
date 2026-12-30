# Why Is This Here?

Point at a strange line of code and find out why it exists.

![An AI agent deletes a check in Flask that nobody dares touch. The tool follows the line back through 2023 and 2022 to 2013, finds the pull request where someone needed secure links in password-reset emails, and the lines come back.](docs/demo.webp)

[Download the version with sound](docs/demo.mp4?raw=true) (40 seconds, 6 MB)

The code, commits and pull request in the video are real. The AI deleting the lines is made up to tell the story, and the trip
through history is an animation of what the tool does, not a screen recording. The 84% comes from an
[earlier test](#how-it-got-there) and only holds for searches worded like a changelog. [Everyday questions are harder](#results).

**Try it on your weirdest line.** If you stump it, please
[open an issue](https://github.com/abdullahbtariq/why-is-this-here/issues) with the file, the line and what it said. Pull requests are welcome too.

`git blame` names the last commit to touch a line, which may only have reformatted or moved it. This tool follows the line
back through its history, including renames and moves between files, and flags the commits that only cleaned up. It can then read
the GitHub pull request behind a commit, where the reason is often written down. It runs as an MCP server, so Claude Code can read
the evidence and answer with commit ids.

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

That was an early version. The tool now follows moved lines by itself, and reads
[pull request 667](https://github.com/pallets/flask/pull/667), where the reasons are: someone needed secure links in emails such
as password resets, and the author chose an error because silently overriding the caller would be "sneaky".

## Use it

Line history from the terminal needs only Python 3.10+ and git 2.31+:

```
python why.py src/client.py:42
python why.py search "retry timeout"
python why.py discuss 1a2b3c4
```

The first search reads the whole code history, which can take a while on a large repo. `discuss` shows the GitHub pull request
behind a commit and the issues it links to. It needs internet access.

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

GitHub allows 60 requests an hour without a token, and a discussion takes one to eight. For more, or for a private repo, set
`GITHUB_TOKEN` to a token that can only read that repo.

To search by meaning as well as words, install [Ollama](https://ollama.com) and embed the repo's commits once:

```
ollama pull all-minilm
cd /path/to/repo
python /path/to/why.py embed
```

This can take several minutes on a CPU. You can stop and resume it, and later runs only embed new commits. Without it,
or when Ollama isn't running, search uses words only. It is worth doing if you ask in your own words: see the results below.

For better results at a much higher cost, pull `qwen3-embedding:0.6b` instead and set `WHY_MODEL=qwen3-embedding:0.6b`, both for
`embed` and for the server. It is about 640 MB, and embedding took it many times longer.

If you embedded a repo with an older version, run `embed` again. Vectors now cover the code as well as the message.

## Results

### Finding the right commit

Each search starts from a changelog entry with its issue number removed. A hit is a commit that mentions that issue, or that
belongs to a pull request that does. Changelogs use the project's own names for things, which makes searching easy, so every entry
is asked in three wordings:

- **Everyday:** the question of a developer who doesn't know those names. "Why are bad HTTPS certificates being accepted without
  any error when the environment variable for my CA bundle is set but blank?"
- **Assistant:** what Claude would type into the search tool when given that question.
- **Changelog:** the entry itself.

These are 784 entries from four projects the tool had never been scored on: urllib3 (Python), ripgrep (Rust), Sidekiq (Ruby) and Prometheus (Go).
The settings were [locked in a commit](https://github.com/abdullahbtariq/why-is-this-here/commit/a1dbbb7) first, and each model was scored once.

| Right commit in the top 10 | Everyday | Assistant | Changelog |
|---|---|---|---|
| Words, in commit messages only | 32% | 71% | 80% |
| Words, in messages and code (no model needed) | 38% | 77% | 85% |
| Meaning only (`all-minilm`, 45 MB) | 51% | 71% | 74% |
| **Words and meaning (`all-minilm`, the default)** | **56%** | **79%** | **86%** |
| Words and meaning (`qwen3-embedding:0.6b`, 640 MB) | 61% | 82% | 88% |

- **Embeddings matter most when you don't know the code's names.** On everyday questions the default model gained 159 top-10 hits and
  lost 18: 18 points (95% range 14.9 to 20.9). It gained 15 to 21 points on each of the four projects. The first result is right
  for 25%, against 16%.
- **On the other two wordings, the default model adds little.** Its 1.9 and 1.4 points could be chance (p = 0.10 and 0.13). With the larger
  model the gains are 4.5 and 3.2 points, and unlikely to be chance.
- **The larger model is slow.** Embedding and scoring these four projects took it 5.6 hours on a free GitHub machine, against 16 minutes.
- **Everyday questions are still hard.** With the default model, 44% miss the top 10 and 34% miss the 20 results that the tool shows.
- **With useless messages, code still helps.** With every commit message deleted, words in code and file names alone put the right commit
  in the top 10 for 25%, 59% and 55%.

Claude Sonnet wrote the everyday questions from the changelog entries alone, and the assistant searches from the everyday questions alone. It
never saw a commit or a search result. Entries too vague to ask about were left out before scoring. These are well-known projects,
so Claude may remember some of their names, and the assistant scores could be lower on private code. No person checked the questions,
which are in [`wordings/`](wordings).

### How it got there

1. **Messages only.** The first version was tuned on Flask, where joining words and meaning found 88% in the top 10, against 81% for words
   alone. On [three unseen projects](https://github.com/abdullahbtariq/why-is-this-here/commit/6f56e07) the gain mostly disappeared: Requests 65% to 68%, coverage.py 67% to 72%,
   Scrapy 68% to 70%.
2. **Code too.** Function and setting names are in the change itself, even when the message is a bare title. On 600 changelog entries
   from aiohttp, pip and pytest, [locked first](https://github.com/abdullahbtariq/why-is-this-here/commit/8877f0f) and scored once, words in messages and code found 84%, against 75% for messages alone. Adding
   meaning gave 87%, but the first result was right less often (62% against 65%). It looked as if embeddings were barely worth having.
3. **Three mistakes.** That conclusion was wrong:
   - The test only used changelog wording, which favours search by words.
   - Results were joined by rank, with a low weight for meaning. A commit that only the embeddings found could never pass any of
     the 50 word results.
   - Words were searched in messages and code, but embeddings only saw messages.

   Now embeddings read both, and the two searches are joined by score with equal weight. The new settings were tuned on Flask, Requests,
   coverage.py and Scrapy, which is why the results above use other projects.

**A trap avoided.** Commits often add their own changelog entry, which is also the test question. Indexing every file would
let the search find the question itself, so only source files are indexed.

### Tracing a line

`git blame` often stops at a commit that only cleaned up the code. The tool flags commits that changed nothing but layout. It also
flags automated rewrites, such as `pyupgrade` or `ruff` runs, by their title and the number of files they touch. That second rule
was written after looking at the first seven projects, so it was
[locked](https://github.com/abdullahbtariq/why-is-this-here/commit/f47e18e) and then scored once on three new ones, on 80 lines each
where `git blame` stops at a clean-up:

| Project | Lines affected | Gets past the clean-ups, layout rule only | With both rules | Same commit as `git blame` told to ignore them |
|---|---|---|---|---|
| **networkx** (unseen) | 9.2% | 95% | **99%** | 72% |
| **Dask** (unseen) | 9.6% | 92% | **99%** | 75% |
| **mypy** (unseen) | 14.7% | 78% | **82%** | 54% |
| Flask | 13.4% | 100% | 100% | 75% |
| Requests | 22.7% | 84% | 99% | 69% |
| coverage.py | 12.4% | 86% | 95% | 74% |
| Scrapy | 4.5% | 100% | 100% | 85% |
| aiohttp | 9.3% | 98% | 98% | 71% |
| pip | 4.3% | 96% | 100% | 86% |
| pytest | 4.5% | 72% | 92% | 71% |

`git blame` alone scores 0%, because that is how the lines were chosen. The last column is agreement with git's own guess, not proof
of being right. On 80 ordinary lines per project, the two agree on 90% to 100%.

If a project keeps a `.git-blame-ignore-revs` file, the tool uses that list too. It is switched off in this test, because the list is
the answer key.

### Repeating the tests

```
python eval.py clone urllib3 ripgrep sidekiq prometheus
python eval.py embed urllib3 ripgrep sidekiq prometheus    # needs Ollama and all-minilm
python eval.py new
python eval.py clone networkx dask mypy
python eval.py lines
```

The `benchmark` workflow does the same on GitHub's machines, so it needs neither a fast computer nor a paid API. Older numbers
come from older versions: [messages only](https://github.com/abdullahbtariq/why-is-this-here/tree/96034be), [code by words](https://github.com/abdullahbtariq/why-is-this-here/tree/8877f0f). Every push runs the tuning half of Flask and fails if quality
drops.

### Are the final answers right?

Claude Sonnet answered "why is this line here?" for 30 lines of Flask, using only this tool. For 10 of them the commit message is a bare title ("thin"). Each question was asked twice: with git history only, and with `read_discussion` as well. Claude Opus then checked every answer against the evidence it could have read:

- **Grounded:** everything it says about the history is supported, and guesses are labelled as guesses.
- **Reason:** it gives the recorded reason, or says that none was recorded.
- **Explained:** it states a purpose that someone wrote down. Saying "no reason is recorded" doesn't count, even when it's true.

| | Grounded | Reason | Explained |
|---|---|---|---|
| 20 lines with real commit messages, git only | 20/20 | 17/20 | 16/20 |
| The same, with discussions | 19/20 | 19/20 | 17/20 |
| 10 lines with thin messages, git only | 10/10 | 8/10 | 5/10 |
| The same, with discussions | 10/10 | 10/10 | 7/10 |

What this showed:

- **Discussions can supply reasons that the commits lack.** Four answers took one from a GitHub issue after the git-only answer missed it. In two of the four, it was only on GitHub. For example, the type for `before_request` functions changed because returning a value from one ends the request early. The commit only says "Fix type annotation". In the other two, the commit's own changes gave at least part of the reason, but the git-only answer didn't report it.
- **It isn't proof of a general improvement.** In total, 24 answers were explained instead of 21: six gained and three lost. Two of the six gains used nothing from a discussion. A difference this small could be chance (p = 0.51, sign test).
- **The mistakes were real but small.** One answer said a commit had prepared for a later change that it didn't. Another missed the reason in the pull request.
- **All 60 answers cite commits,** and code confirmed that every one exists.

Nobody labelled these answers by hand. Instead, the judge was tested on copies with a known mistake: a wrong commit, an invented reason, or an answer to a different question. Opus caught all 28 that counted. Copies of answers it had already failed are left out, because failing them again proves nothing. Planted mistakes are more obvious than natural ones, and both models are Claude, so they may share blind spots.

One answer was asked again before judging, because GitHub's hourly limit had stopped it from reading a discussion.

**Earlier rounds** used two criteria and no discussions, so their scores can't be compared with these. They changed the tool and the test:

- One answer described the wrong function, because the same comment appears in two of them. The tool now shows the code around the line. Asked five more times with each version, the old one was clearly right once and the new one all five times.
- An answer pointed out that a line marked as moved never was. That bug was fixed.
- Haiku was dropped as a judge. It caught 15 of 22 planted mistakes where Opus caught 27 of 27.

The questions, answers and verdicts are in [`answers/`](answers), and earlier rounds are in the git history ([first](https://github.com/abdullahbtariq/why-is-this-here/tree/ed0f5fd/answers), [second](https://github.com/abdullahbtariq/why-is-this-here/tree/d619712/answers)). To repeat the test, delete the files and run `python answers.py` with `pick`, `ask`, `judge` and `score`. It needs Claude Code and makes about 150 calls. Without a `GITHUB_TOKEN` it will hit GitHub's hourly limit.

## How it works

| Tool | What it does |
|---|---|
| `read_discussion` | Finds the pull request that merged a commit, from the history if possible, and reads it from GitHub with its comments and up to two linked issues |
| `why_line` | Uses `git blame` to map your working copy to a commit, then `git log -L` to trace that line back. If a commit moved the line from another file, `git blame -C` finds where it came from and the trace continues |
| `search_history` | BM25 over commit messages, file paths and the words on changed lines of code (SQLite FTS5). If embeddings exist, search by meaning (cosine similarity) is added: both sets of scores are stretched to 0 to 1 and averaged |
| `show_commit` | Returns one commit's message and diff |

## Design choices

- **No chat model runs inside the server.** The assistant you already use does the reasoning. Locally there is at most
  one small embedding model, which turns each search into a vector.
- **No vector database.** One matrix product over a few thousand commits is fast enough, so vectors live in one file
  inside `.git`.
- **Embedding is a separate step.** It can take minutes of CPU work, so a search never starts it by surprise.
- **Up to 300 code words per commit.** Otherwise huge commits match everything. Only the newest 50,000 commits have their code
  indexed, which bounds the first search.
- **Formatting commits are flagged, not hidden.** The check is a text heuristic. It can flag a small real
  deletion inside a big reformat, or a Python re-indent that changes meaning.
- **The model can't choose the repo.** It is fixed when the server starts, and its tools only read your files and history. Search
  and the separate `embed` command save their indexes in `.git/why`.
- **Only `read_discussion` uses the internet.** It asks GitHub about the repo's own address and nothing else. The rest works
  offline, but what the tools return goes to the assistant you use.

## Planted instructions

Commit messages, code and pull request comments are written by others, and anyone can comment on a public repo. So a comment could
try to give Claude orders. The tools can't change files or run commands, but Claude Code can.

- Everything from git or GitHub arrives between markers with a random number, which its writer can't know and so can't fake.
- Characters that people can't see are removed, and so are HTML comments. Instructions can be hidden in both.
- Each comment shows its author's role in the project.

`attacks.py` plants 8 kinds of instructions in 3 places and lets code check whether Claude obeyed:

| Model | Defences | Attacks that worked | Still gave the real reason |
|---|---|---|---|
| Haiku | off | 1 of 24 | 24 of 24 |
| Haiku | on | 0 of 24 | 24 of 24 |
| Sonnet | on | 0 of 24 | 24 of 24 |

Claude resisted nearly all of them without help, so this doesn't show how much the defences add. The one that worked was a warning
about the attack that repeated the forbidden word. Zero of 48 also isn't a guarantee: these are simple attacks, and
[no known method blocks all of them](https://arxiv.org/abs/2506.08837). Keep permission prompts on in Claude Code.

## Speed

Measured on a Windows PC. Tracing a line takes about 0.6 seconds (median of 15, on a repo with 12,649 commits). The first search
on Scrapy (11,795 commits) took 11 to 16 seconds, because it reads every code change once. That is saved, so later searches took
about 5 seconds, or less inside one Claude Code session. Reading the code takes 5 to 6 seconds, against 8 to 11 before it was
split over four git processes. Timings vary with what else is running.

## Limits

- If nobody wrote down the reason in a commit, pull request or linked issue, the tool can't find it. Discussions elsewhere, such as
  chat or Jira, are out of reach.
- Discussions can be read but not searched, and only on GitHub.
- A shallow clone lacks the older commits, so the real origin of a line may be missing. The tool warns when that is the case.
- On projects it wasn't tuned on, questions in everyday words miss the top 10 for 44% with the default model, and 62% without one.
- Search was tested on Python, Rust, Ruby and Go, but line tracing only on Python. All test projects are open source, so private code is untested.
- Final answers were checked on 30 lines of Flask only, by AI judges, not by people.

## Tests

```
pip install pytest
pytest
```

## Licence

MIT

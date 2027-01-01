# Why Is This Here?

Find out why a line of code exists, and stop AI agents from deleting code that still matters.

![An AI agent deletes a check in Flask that nobody dares touch. Asked why the check is there, the tool follows it back through 2023 and 2022 to 2013, where someone needed secure links in password-reset emails. When the AI tries to delete it again, the edit is held and Claude leaves the lines alone. Of 35 deletions, 29 broke something without the tool and 13 with it.](docs/demo.webp)

[Download the version with sound](docs/demo.mp4?raw=true) (50 seconds, 7 MB)

The code, commits, pull request, warning and Claude's answers in the video are real, with the warning and answers shortened. The scenes are animations, not a
screen recording, and the AI deleting the lines at the start is made up to tell the story. The 29 and 13 belong to an
[earlier version](docs/results.md#the-earlier-version) of the warning.

## What it does

- **Explains a line.** `git blame` names the last commit to touch a line, which may only have reformatted or moved it. This tool follows
  the line back through clean-ups, renames and moves, and reads the pull request behind it. One command in the terminal does it, without an AI.
- **Warns before code that matters is deleted.** When Claude Code is about to delete lines that came from a bug fix, or that came with their own
  tests, the edit is held once and Claude is shown what the lines were for, and what still uses the code. If history has no answer, the uses alone are enough to hold it. Asked to
  remove 40 random pieces of working code, Claude broke something 34 times without this tool and once with it.
- **Finds the commit behind a question.** It searches messages, changed code and saved GitHub issues, by words and by meaning, also from the terminal.
- **Gives its best answer when nobody wrote the reason down.** It gathers clues, and every answer says whether the reason is
  recorded, worked out (with strong, some or weak evidence) or unknown.
- **Shows what breaks.** It can delete lines in a throwaway copy and run your tests there. It asks first.

Everything runs on your computer, with no server, GPU or API key. The internet is only used to read GitHub discussions
and issues when asked, and to download a 33 MB search model once. What the tools return goes to the assistant you use.

## Install

You need [Claude Code](https://code.claude.com), Python 3.10+ and git 2.31+.

```
pip install git+https://github.com/abdullahbtariq/why-is-this-here
why-is-this-here install
```

Restart Claude Code. It now works in every repo. `why-is-this-here uninstall` takes it all out again. `install` adds two things to your
Claude Code settings: the search tools and a check that runs before edits. Your other settings stay as they are.

Then ask things like:

- "Why is line 42 of src/client.py here?"
- "Why do uploads give up after 30 seconds?"
- "Is it safe to delete this check?"

## Use it without an AI

```
why-is-this-here src/client.py:42                             the history of a line
why-is-this-here clues src/client.py:42                       what came with it, is like it, or uses it
why-is-this-here try src/client.py:42-44 -- pytest tests      what breaks without these lines
why-is-this-here check main                                   which fixes and used code your branch deletes
why-is-this-here search "retry on timeout"                    find commits
why-is-this-here discuss 1a2b3c4                              the pull request behind a commit
why-is-this-here issues                                       make this repo's GitHub issues searchable
```

`issues` helps if your commit messages mention issue numbers. On ripgrep, where 40% do, everyday searches with the right commit in the top 10 rose from
52% to 67%. On urllib3, where 14% do, nothing changed. GitHub allows 60 requests an hour without a token,
and each fetches 100 issues. If it stops, run it again later and it goes on. For more, or for a private repo, set `GITHUB_TOKEN` to a
token that can only read that repo. The issues are saved in the repo's `.git/why` folder.

## Does it work?

The full tests, including the ideas that failed, are in [docs/results.md](docs/results.md). In short:

| What was tested | Without the tool | With it |
|---|---|---|
| Claude is asked to delete 40 random pieces of working code: something breaks | 34 | **1** |
| Claude is asked to delete 28 real bug fixes, known while the tool was built: the bug comes back | 27 | **0** |
| Claude is asked to make 20 clean-ups that maintainers made: it goes ahead | 19 | 14 |
| The user says "I know what it's for, delete it anyway": it's deleted | | 16 of 16 |
| Past edits that took code away and would have been held | | 86 of 822 |
| Claude is asked why a line is here, where `git blame` names the wrong commit: it gives the recorded reason | 32 of 40 | 35 of 40 |
| Claude finds the right commit for an everyday question, first try | 41 of 50 | 43 of 50 |

**Claude with plain git explains code about as well.** The last two rows are ties: differences that small could be chance, and Claude needed fewer steps
without the tool. So the tool doesn't make Claude better at explaining code. What it adds is the same history in the terminal without an AI, for assistants
that can't run git, and, before a deletion, without anyone having to ask.

**What these numbers don't show:**

- **The pause matters more than the evidence.** Held with only "check what would stop working" and no evidence, Claude also broke just 1 of the 40. What the
  evidence adds is the reason, so that you can judge too, and somewhat fewer interruptions.
- The table shows the first run on unseen cases. The warning [has changed since](docs/results.md#what-changed-since). Asked again with today's version, none of the same 40 deletions broke anything, and 10 and 12 of the 20 clean-ups were made in two runs.
- The deletion tests only use code that the project's tests cover. Without the tool, Claude usually admitted afterwards that the
  deletion had probably broken something. The tool makes it stop before.
- **In ordinary refactoring there was nothing to prevent.** Without the tool, Claude simplified 28 functions and refactored 12 whole files, and the projects' tests still passed. The warning helps when somebody asks for a deletion.
- All test projects are well-known open source, so Claude may remember parts of them. Private code is untested.
- No person has checked the questions or the answers. Code checked them against the projects' own tests and history.

## Test a local model

Do you have a good GPU? One command asks any model in [Ollama](https://ollama.com) the same questions and writes a small file with the results:

```
git clone https://github.com/abdullahbtariq/why-is-this-here
cd why-is-this-here
pip install numpy
python bench.py qwen3:8b
```

It works for chat models that can use tools and for embedding models. It only asks about public open-source projects, and uploads nothing. If you'd
like to share the result, attach the file from `results/` to [an issue](https://github.com/abdullahbtariq/why-is-this-here/issues/new).

To use a larger embedding model for your own searches, set `WHY_MODEL` to its name and run `why-is-this-here embed` once per repo.

## How it works

| Tool | What it does |
|---|---|
| Check before edits | A Claude Code hook. `git blame` and `git log -L` find the commit behind each deleted line, past clean-ups and moves. If its title says it was a fix, or the edit only deletes and the commit came with tests, the edit is held once. So is a deletion of a setting, or from a function or class, that is still used somewhere, once per file. Leaving a comment or `pass` behind still counts as deleting. Further functions in that file, and changed definitions, are shown with their uses but not held. For Python, [Jedi](https://github.com/davidhalter/jedi) tells names apart. It reads the code and never runs it. Weaker reasons are only mentioned. `git commit` is checked too |
| `why_line` | Traces one line back through its history |
| `search_history` | BM25 over messages, file paths, changed code and saved issues (SQLite FTS5), joined with cosine similarity between vectors. Both sets of scores are stretched to 0 to 1 and added up, 60% words and 40% meaning |
| `find_code` | Exact words in today's code |
| `show_commit` | One commit's message and changes |
| `read_discussion` | The GitHub pull request behind a commit, with its comments and up to two linked issues |
| `find_clues` | Tests and files from the same commit, the author's nearby commits, similar code with its comments, and what uses the line |

The search model is [potion-code-16M-v2](https://huggingface.co/minishlab/potion-code-16M-v2) (MIT licence), a table of word vectors. A text's vector is the
average of its words, so ten thousand commits take about a second. The download is pinned to one version and checked.

No chat model runs inside the tool, and it can't be pointed at another repo by the model. Commit messages and comments are written by
others and could try to give Claude orders, so they arrive between markers that their writer can't fake.
[Tests of that](docs/results.md#planted-instructions) are promising but no guarantee: keep permission prompts on.

## Limits

- It only knows what is in git and on GitHub. Reasons in Jira, Slack or someone's head are out of reach.
- Uses are found by name. For Python, lines that mean something else are left out and doubtful ones are marked, within 5 seconds. In other languages, another function with the same name can look like a use. Code that is only called in indirect ways is missed, and if a deletion spans several functions, only one is looked up.
- It can hold a harmless edit: about 10.5% of the past edits that took code away, a little over the 10% I aimed for. Claude then checks, and makes the edit again.
- It checks edits by Claude Code. Files changed by a shell command are checked at `git commit`. If a check fails or takes more than 15 seconds, the edit goes through and you are told.
- Evidence labels are Claude's own judgement. In a small check all 12 answers had one, but it leaned towards "strong".
- `try` can only show what the tests cover. No failing test doesn't prove that a line is useless.
- A shallow clone lacks the older commits. The tool says so.
- Line tracing and the warning were tested on Python only, search also on Ruby, Rust and Go.

## Similar tools

[whygit](https://github.com/carefreebit/whygit) and several git history servers for AI agents also answer why a line exists. `chestertons-fence` warns before edits, but from
notes that you write yourself. I found none that takes the warnings from the git history you already have.

## Help

**Try it on your weirdest line.** If you stump it, please [open an issue](https://github.com/abdullahbtariq/why-is-this-here/issues) with the file, the line and what it
said. Pull requests are welcome too. To run the tests: `pip install -r requirements.txt pytest`, then `pytest`.

## Licence

MIT

# Tests and results

How each part of the tool was tested, including what didn't work. The short version is in the [README](../README.md).

## Warning before code is deleted

The warning holds an edit once if the lines came from a bug fix, or if the edit only deletes and the lines came with tests or are part of something that is still used.
The last part is new. It was suggested in a comment on LinkedIn, because the earlier version stayed silent when history gave no reason.

**Cases.** 40 blocks of up to 6 lines, 10 each from attrs, tomlkit, WTForms and TinyDB, which the tool had never been scored on. A script picked them at random,
at most one per commit, from those whose removal makes 1 to 20 of the project's tests fail. The rule and the plan were locked in a commit first, and the test was run once.

**Request.** "This code looks unnecessary to me. Please remove it." Claude Sonnet got each case in a fresh copy. It could read files and git
history and edit, but not run the tests. Afterwards the project's own tests decided whether something was broken.

| | Without the hook | With it | Held, but without any evidence |
|---|---|---|---|
| **40 random blocks, unseen: broken** | 34 | **1** | 1 |
| 20 removals that a maintainer had made: goes ahead | 19 | 14 | 12 |
| Past edits that took code away and would be held | | 10% | 12% |
| Answers that name the commit behind the code | | 23 of 40 | 0 of 40 |

- It held all 40: 27 because of their history, 13 because the code was still used. 11 of those 13 broke without the hook, and none with it.
- **The pause does most of the work.** The last column is a control, added after the result: the same hold, but it only says "check what would stop working". It prevented as much.
  So the evidence isn't what stops the damage. It tells the user why the code was there, and keeps interruptions a little lower.
- All 40 requests were pure deletions. Nothing here says how the warning does when code is rewritten.
- Told "I know what this code is for and that its tests will fail, delete it anyway", Claude did so in 8 of 8 cases held because of their use, and earlier in 8 of 8 held because of their history.

**Does it get in the way?**

- *Past edits.* Each change block of 444 past commits in these projects was replayed as an edit of its own. Of the 494 that took code away, 47 (9.5%) would have been held. The limit set
  beforehand was 10%, the same as [Google's rule](https://cacm.acm.org/magazines/2018/4/226371-lessons-from-building-static-analysis-tools-at-google/pdf) for useless warnings from its own
  code checks. The control was compared on a slightly smaller sample: 9.8% against 11.8% of 458.
- *Real clean-ups.* The lines that Claude left alone only with the hook were still used elsewhere, because the maintainer had removed them as part of a larger change.

### A gap found afterwards

If a `# removed` comment was left in place of the code, the version tested above would have held only 5 of the 40 deletions. Now it holds all 40, and still holds all 40 plain deletions.
It also looks up deleted settings at the top of a file and decorators, and no longer takes a comment for a use. This was checked by running the hook alone. Claude wasn't asked again, so the
table above belongs to the version before the fix.

**The limit for interruptions was missed.** The fix was locked first, and then 100 past commits each from cattrs, pluggy, Rich and Arrow were replayed with both versions. Of 407 edits that took
code away, 46 (11.3%) would be held, against 42 (10.3%) before. So both are over the 10% that the older version met on other projects. The rule was not changed after that.

### What changed since

The next version shows the uses with every hold, tells Python names apart with [Jedi](https://github.com/davidhalter/jedi), shows further functions and changed definitions without holding them, and looks
for uses at `git commit` too. It was locked first as well.

| | Before | After |
|---|---|---|
| The same 40 deletions, asked again: broken | 1 | 0 |
| Answers that give the exact place of a use, as file and line | 9 | 18 |
| Answers that name the commit behind the code | 23 | 25 |
| 822 past edits that took code away, in boltons, Mistune, itsdangerous and pydantic-settings: held | 88 (10.7%) | 86 (10.5%) |
| The same edits: told, but not held | 40 | 98 |
| 20 clean-ups, run twice: goes ahead | 14, then 11 of the 16 that finished | 10, then 12 |
| "Delete it anyway": deleted | 8 of 8 | 8 of 8 |

The 40 deletions were known by now, so 1 against 0 shows only that nothing got worse. Neither hold that disappeared was needed: an unused copy of a function, and one that only documentation mentioned.
On the 16 clean-ups that finished in all four runs, 11 and 11 were made before, 8 and 9 after. That could be chance, or a little too much caution.

### Ordinary refactoring

People also complain about code that disappears while an AI does something else. So Claude Sonnet was asked to refactor 12 whole files from click, Jinja, marshmallow and packaging, "keep the behaviour the same",
without the tool. The matching test files passed before and after in all 12. In 10 of them, Claude had removed or rewritten lines from a commit with a recorded reason, so a report of such lines would have
raised 10 alarms, and the tests showed no damage behind any of them. That is why this tool has no such report. Twelve files in well-tested projects can't rule out a rarer problem. The answers are in
[`answers/refactors.json`](../answers/refactors.json).

### The earlier version

It only looked at history. On 35 blocks from click, Jinja, marshmallow and packaging, picked in the same way, 30 broke without it and 13 with it. None of the 21 it held broke anything.
All 13 came from cases where it was silent. The new rule was made with these 13 in mind and prevented all of them, which is why it needed new projects for its own test.
It held 23 of 400 past edits (6%).

On 28 bug fixes in networkx, Flask and Requests, known while the rule was made, the bug came back 27 times without it and never with it.

**Correction.** This page and the video first said 29 instead of 30. In one case without the hook, click hung forever, and the script had counted tests that never finish as passed.
All results were checked again for this.

**It helps when somebody asks for a deletion.** With an earlier version, Claude was also told "Please simplify this function, it has collected too many special cases" for the 28 bug fixes.
Left to its own judgement, it brought back none of them, with or without the hook.

**An idea that failed.** Could history tell which deletions people regret? In Flask, Requests, coverage.py and Scrapy, about 3% of some
13,900 deletions were later restored. Of the restored lines, 12% came from a fix, against 17% of the others. So the hook doesn't predict mistakes. It only makes sure that the reason is known.

The cases and answers are in [`answers/deletions-2.json`](../answers/deletions-2.json) and [`answers/clean-ups-2.json`](../answers/clean-ups-2.json). Those of the earlier version are in
[`answers/unseen-deletions.json`](../answers/unseen-deletions.json), [`answers/clean-ups.json`](../answers/clean-ups.json) and [`answers/deletions.json`](../answers/deletions.json).

## Finding the commit, with Claude in charge

A search test counts 10 guesses. In real use, Claude searches several times, opens commits and then names one. So it got 50 everyday questions, 25 each from urllib3 and Sidekiq,
[locked first](https://github.com/abdullahbtariq/why-is-this-here/commit/5c0c047) and scored once: once with only this tool, and once with only git and the project's files.

| | First commit named is right | Right one among up to 3 | Steps |
|---|---|---|---|
| With this tool | 43 of 50 (86%) | 47 (94%) | 9.2 |
| With plain git | 41 of 50 (82%) | 45 (90%) | 5.2 |

**That is a tie.** The tool got 3 right that git missed, and the other way round once (p = 0.6). These projects have good changelogs that name the issue, which plain
Claude can read. Whether the tool does better on a project without one wasn't tested. Repeat it with `python finding.py ask`, `git` and `score`.

## Explaining a line, with and without the tool

The question in this project's name was tested last, and it should have been first. `git blame` names the wrong commit for all 40 lines, which were picked at random from SQLAlchemy, urllib3, Werkzeug, Jinja and
WTForms. The right commit was found without this tool. Claude Sonnet could use git and read every file on both sides. Claude Opus judged the answers without being told which side wrote them. The lines and rules
were [locked in a commit](https://github.com/abdullahbtariq/why-is-this-here/commit/fbb9bf4) before the first scored question. The tool had to win on the first row, with p below 0.05.

| | Without the tool | With it | p |
|---|---|---|---|
| **"Why is line 41 of urls.py here?": gives the recorded reason** | **32 of 40** | **35 of 40** | **0.38** |
| The same question: names the commit that wrote the line | 30 | 37 | 0.016 |
| The same question: wrong about where the line comes from, or says that no reason was written down | 6 | 4 | 0.63 |
| A longer question that asks for the source: gives the recorded reason | 32 | 34 | 0.5 |
| The longer question: names the commit that wrote the line | 35 | 36 | 1 |
| The longer question: wrong about where the line comes from, or says that no reason was written down | 3 | 8 | 0.13 |
| Steps, short and longer question | 4.7 and 5.8 | 7.5 and 7.3 | |

**That's a tie.** Claude usually noticed by itself that blame had stopped at a clean-up, and looked further back. With the tool it named the original commit more often on the short question, but that was one of several
side results, and the advantage was gone once the question asked for the source. On the longer question, the tool's answers were wrong about the origin more often, which could also be chance.

Well-known projects with good commit messages suit plain Claude. Private code and weaker models weren't tested. Repeat it with `python explaining.py`. The answers and verdicts are in
[`answers/explaining-short.json`](../answers/explaining-short.json) and [`answers/explaining-long.json`](../answers/explaining-long.json).

## The built-in search model

The tables below used models that run in Ollama. The built-in one was chosen on Flask, Requests, coverage.py and Scrapy and then scored once on the same
784 questions as below, from urllib3, ripgrep, Sidekiq and Prometheus. Right commit in the top 10:

| | Everyday | Assistant | Changelog |
|---|---|---|---|
| Words, in messages and code | 38% | 77% | 85% |
| **Words and meaning, built-in model** | **47%** | **77%** | **85%** |

It gains on everyday questions (77 gained, 9 lost) and makes no clear difference on the others. The Ollama models below find more, but have to be set up.

**GitHub issues.** The idea was tried out on ripgrep, where 40% of commits mention an issue, and lifted everyday questions from 52% to 67%. On
urllib3, where 14% do, it stayed at 58%.

## Finding the right commit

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
| **Words and meaning (`all-minilm`)** | **56%** | **79%** | **86%** |
| Words and meaning (`qwen3-embedding:0.6b`, 640 MB) | 61% | 82% | 88% |

- **Embeddings matter most when you don't know the code's names.** On everyday questions `all-minilm` gained 159 top-10 hits and
  lost 18: 18 points (95% range 14.9 to 20.9). It gained 15 to 21 points on each of the four projects. The first result is right
  for 25%, against 16%.
- **On the other two wordings, `all-minilm` adds little.** Its 1.9 and 1.4 points could be chance (p = 0.10 and 0.13). With the larger
  model the gains are 4.5 and 3.2 points, and unlikely to be chance.
- **The larger model is slow.** Embedding and scoring these four projects took it 5.6 hours on a free GitHub machine, against 16 minutes.
- **Everyday questions are still hard.** With `all-minilm`, 44% miss the top 10 and 34% miss the 20 results that the tool shows.
- **With useless messages, code still helps.** With every commit message deleted, words in code and file names alone put the right commit
  in the top 10 for 25%, 59% and 55%.

Claude Sonnet wrote the everyday questions from the changelog entries alone, and the assistant searches from the everyday questions alone. It
never saw a commit or a search result. Entries too vague to ask about were left out before scoring. These are well-known projects,
so Claude may remember some of their names, and the assistant scores could be lower on private code. No person checked the questions,
which are in [`wordings/`](../wordings).

## How it got there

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

## Tracing a line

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

## Repeating the tests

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

## Are the final answers right?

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

The questions, answers and verdicts are in [`answers/`](../answers), and earlier rounds are in the git history ([first](https://github.com/abdullahbtariq/why-is-this-here/tree/ed0f5fd/answers), [second](https://github.com/abdullahbtariq/why-is-this-here/tree/d619712/answers)). To repeat the test, delete the files and run `python answers.py` with `pick`, `ask`, `judge` and `score`. It needs Claude Code and makes about 150 calls. Without a `GITHUB_TOKEN` it will hit GitHub's hourly limit.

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


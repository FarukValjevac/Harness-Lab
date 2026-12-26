# Results

> **WIP (work in progress):** the final results are still to come. On 29 November 2026, a free 3B model passed 0 of 4 tasks on its own and 4 of 4 inside the harness, with one run per task. On 25 December 2026, on slower machines and with three runs per task, on all 12 tasks, it passed 0 of 36 runs on its own and 0 to 2 of 36 inside the harness ([table](#the-3b-model-with-and-without-the-harness)). Stronger models pass almost all of these tasks without the harness too. On harder tasks, Claude Haiku 5.5 passed more with the harness than without it, but not by enough to be sure, and the reviewer seems to add the most. Claude Sonnet 5.6 passes nearly all of them without it. [STUDY.md](STUDY.md) has what each part adds, per model.

Results are written by `harness eval` to this folder. Each file names the model and provider, the harness version and, in a table of roles, the provider, model and endpoint of every role (files from before versions existed name only the model and provider); it shows the averages per run with their noise ([how to read them](../docs/HARNESS.md#running-an-eval); older files have fewer measures, count only the worker's tokens and have no noise) and how many attempts a task had (`max_attempts`; the tables without that column had one), and every trace starts with the same version, providers, models and endpoints, so results from hosted models stay comparable when a model name later points elsewhere. The run of 29 November 2026 ([`2026-11-29-harness-coder-bare+full.md`](2026-11-29-harness-coder-bare+full.md)), qwen2.5-coder 3B with an 8,192-token context window, one run per task:

| Harness | Passed | Code | Research | Avg steps | Avg time |
|---|---|---|---|---|---|
| bare | **0/4** (0%) | 0/3 | 0/1 | 5.2 | 1.4 min |
| full | **4/4** (100%) | 3/3 | 1/1 | 18.0 | 7.9 min |

| Task | bare | full |
|---|---|---|
| fix-word-count | ✗ | ✓ |
| research-python | ✗ | ✓ |
| slugify | ✗ | ✓ |
| title-small-words | ✗ | ✓ |

**What this run shows.** In this run the same 3B model failed every task on its own and passed every task inside the harness. The bare model stopped early: it averaged about five steps and declared the work done before the change was made or tested. Without checks nothing stops it, so the first plain-text reply ends the run. With the full harness it can't finish until ruff, mypy, pytest and the reviewer agree (or, for research, the citation check passes). It took more steps to get there, and the hidden graders confirmed the work.

## The 3B model with and without the harness

All published runs of the same model, qwen2.5-coder 3B with an 8,192-token context window, without the harness (`bare`) and with it (`full`). The last column counts only the 4 tasks of 29 November, which are among the 12:

| Date | Harness | Machines | Tasks × runs | bare | full | The 4 tasks of 29 November: bare, full |
|---|---|---|---|---|---|---|
| 29 November 2026 ([file](2026-11-29-harness-coder-bare+full.md)) | v1's agent loop, commit not recorded | one faster machine, not named in the file ([#210](https://github.com/FarukValjevac/Harness-Lab/pull/210)) | 4 × 1 | **0/4** | **4/4** | 0/4, 4/4 |
| 25 December 2026 ([file](2026-12-25-harness-coder-bare+full-v1-loop.md)) | v1's agent loop, `e1895df` | GitHub's free Linux runners, no GPU | 12 × 3 | 0/36 | 0/36 | 0/12, 0/12 |
| 25 December 2026 ([file](2026-12-25-harness-coder-bare+full.md)) | v2's agent loop, `e729915` | GitHub's free Linux runners, no GPU | 12 × 3 | 0/36 | 2/36 | 0/12, 2/12 |
| 25 December 2026 ([file](2026-12-25-harness-coder-full+no-guides+no-checks+no-reviewer+no-reset.md)) | v2's agent loop, `c7fdbeb`, 16 minutes per session | GitHub's free Linux runners, no GPU | 12 × 3 | – | 1/36 | –, 1/12 |

An eval before the one of 29 November passed 0 of 4 both ways because of bugs in the harness, which were fixed first ([#43](https://github.com/FarukValjevac/Harness-Lab/issues/43)). In the run at `e729915`, 34 of the 36 runs with the harness ended at the time or step limit. The runs with one part switched off are in the next section and in the last file of the table.

## Ablations: one part switched off

Each configuration is the full harness with one part removed ([`2026-11-30-harness-coder-no-guides+no-checks+no-reviewer+no-reset.md`](2026-11-30-harness-coder-no-guides+no-checks+no-reviewer+no-reset.md)). Same model, same 4 tasks, one run per task:

| Harness | Passed | Code | Research | Avg steps | Avg time |
|---|---|---|---|---|---|
| no-guides | **0/4** (0%) | 0/3 | 0/1 | 24.5 | 6.5 min |
| no-checks | **2/4** (50%) | 1/3 | 1/1 | 12.5 | 6.4 min |
| no-reviewer | **1/4** (25%) | 1/3 | 0/1 | 8.8 | 4.1 min |
| no-reset | **1/4** (25%) | 1/3 | 0/1 | 12.0 | 5.5 min |

| Task | no-guides | no-checks | no-reviewer | no-reset |
|---|---|---|---|---|
| fix-word-count | ✗ | ✓ | ✓ | ✓ |
| research-python | ✗ | ✓ | ✗ | ✗ |
| slugify | ✗ | ✗ | ✗ | ✗ |
| title-small-words | ✗ | ✗ | ✗ | ✗ |

**What the ablations show in this one run.**

- *Guides mattered most.* Without `AGENTS.md` and the acceptance criteria, nothing passed. The model took the most steps of any configuration (24.5 on average) and still failed fix-word-count, which every other configuration solved.
- *The harder code tasks failed as soon as any part was off.* slugify (an error in the hidden tests) and title-small-words (one hidden test failing) did not pass in any ablation.
- *The no-checks research pass is a weak one.* The model answered in a single step from memory, without fetching any page. The grader accepted it because the cited Wikipedia page holds the facts. With checks on, the citation check would have rejected a source the agent never read.
- *Reviewer and context reset can't be ranked yet.* Both pass only fix-word-count, and with one run per task a difference of one task is within noise.

**What it doesn't show yet.**

- *How much each part adds, reliably.* Each ablation ran once on 4 tasks. Ranking the parts needs `--repeat` and more tasks, as in the [study](STUDY.md).
- *How it does on new tasks.* These 4 tasks are the ones the first eval run exposed problems on, and the harness was fixed against them ([#43](https://github.com/FarukValjevac/Harness-Lab/issues/43)). The runs of 25 December cover all 12 tasks in the suite ([table](#the-3b-model-with-and-without-the-harness)).
- *How stable it is.* Each task ran once, and the full harness averaged 7.9 minutes against an 8-minute limit per session, so some passes were close to timing out. In later runs on slower machines, each task ran three times and most runs with the harness ended at the time or step limit.
- *A fair research comparison.* In the runs above, the model without guides was never told the `Sources:` answer format that the grader requires, so bare research failed on format, whatever the model knew. Runs from now on name the format in every research task, in every configuration; the results above are unchanged.
- *Whether the harness matters more than the model.* The tables above cover one model. Later runs with stronger models pass almost all of these tasks without the harness, so the tasks are too easy to tell. That needs harder tasks, like those of the [study](STUDY.md). Claude Sonnet 5.6, the strongest model there, passed nearly all of them without the harness, so the question stays open for strong models.
- *How often the reviewer approved.* After two rejections the reviewer lets the work through. The hidden graders still decide pass or fail, but the runs above don't record how often that happened. Runs from now on do: each time is a `review_passthrough` event in the trace, and the *Pass-throughs* column counts them per configuration.

To reproduce: `uv run harness eval --only bare,full --tasks fix-word-count,research-python,slugify,title-small-words`, and for the ablations `--only no-guides,no-checks,no-reviewer,no-reset` with the same tasks.

## The first run on hard tasks

**WIP:** a first small run; more are to come. Claude Haiku 5.5 with low effort on the five tasks of the split `tiny`, three runs of each per configuration, on a GitHub-hosted runner ([`2026-12-25-claude-haiku-5-5-bare+full+no-guides+no-checks+no-reviewer+no-reset.md`](2026-12-25-claude-haiku-5-5-bare+full+no-guides+no-checks+no-reviewer+no-reset.md)).

- *No configuration stands out.* Every one passed fewer than half of its runs, and the differences are within the noise ([how to read it](../docs/HARNESS.md#running-an-eval)).
- *Single tasks can't be compared yet.* With the full harness some tasks passed more often than without it and others less often. With three runs of each, that can be chance.
- *The reviewer costs something.* The full harness cost more per run than the same harness without the reviewer, by more than the noise. Against the bare model the difference is too small to be sure.
- *The tasks were picked with this model.* A task was kept only if the model failed at least two of three tries without the harness ([how](../DATA.md#the-hard-tasks)), so this says little about how often it fails in general.

To reproduce: make `claude-haiku-5-5` the worker as in [docs/MODELS.md](../docs/MODELS.md#claude), with `effort = "low"`, `max_tokens = 16000`, `context_tokens = 100000`, `max_steps = 60`, `max_minutes = 15`, `max_dollars = 0.15` and the model's prices. Put `versions/v001/AGENTS.md` in place of the hard project's `AGENTS.md`, which has changed since. Then run `uv run harness eval --split tiny --repeat 3 --workers 6`.

## The study: what each part adds, per model

**WIP:** two of the three files ended at their limit in dollars before every configuration had run. [STUDY.md](STUDY.md) puts them side by side with the early runs of the 3B model, with every number. All were made after the round of improvement below, on the held-out hard tasks, with low effort and on GitHub-hosted runners (`ubuntu-24.04`): Claude Haiku 5.5 from Anthropic ([first file](2026-12-26-study-haiku.md), [second file](2026-12-26-study-haiku-2.md)) and Claude Sonnet 5.6 from Anthropic ([file](2026-12-26-study-sonnet.md)).

- *With Haiku the harness probably helps.* More runs passed than without it, but by less than twice the noise, and most of the difference comes from the one research task. A run costs more, and a passed task about the same.
- *The reviewer adds the most of all parts with Haiku.* This difference is about twice the noise. The checks matter in the one research task: without them most answers failed the grader's strict check of the citations, though the judge found their facts and sources right. The guides and the context reset show no clear effect.
- *Sonnet passes nearly every run without a harness.* So these tasks can't show what a harness adds to a model of that size.

To reproduce: `uv run harness study` with the options at the top of each file, and the settings named at the end of [STUDY.md](STUDY.md#what-to-keep-in-mind).

## The first round of improvement

**WIP:** one round with one model. In a [round](../docs/HARNESS.md#rounds-of-improvement), the harness lets a model propose a better version of itself, and a rule in code keeps it or rolls it back. This one used Claude Haiku 5.5 with low effort in every role and a limit in dollars ([record](rounds/r001.json), [chart](rounds.svg)).

- *One rule made a large difference.* The improver read the failed runs and found the same miss in all of them: the model added a new module, but did not enter it in the project's import rules. It proposed one rule for `AGENTS.md`, which says so. With it, the model passed most runs of the held-out tasks, instead of only a few. That is far more than the margin set in [`improve.toml`](../improve.toml), so the version was kept as [`v002`](../versions/v002).
- *It also shows a weakness of the hard tasks.* Many of them were hard for this one reason ([more](../DATA.md#the-hard-tasks)). The rule names the step they have in common, so a gain like this can't be expected on other projects or in the next round.
- *The project only hinted at the step.* `AGENTS.md` and `docs/architecture.md` said that `harness-rules.toml` holds the import rules, but not that a new module has to be entered there. With the step written out in `AGENTS.md`, the model nearly always did it.
- *Research did not change through the rule.* The model does not see it in research tasks, so the changes there, up and down, are chance.
- *What was approved,* by the maintainer's agent and not by a person: the proposal for `AGENTS.md`, and the second version of the improver's new [recipe](../recipes/r002.md). The first was sent back, as one point told the improver to overrule the verdict.

The hard project now uses the rules of `v002`. The first run on hard tasks was made before it, the study after it.

## The first rounds on the code

**WIP:** no change to the code was kept yet. In these [rounds](../docs/HARNESS.md#rounds-that-change-the-code) the model proposes changes to the harness's own code instead of its settings and rules. All three used Claude Haiku 5.5 from Anthropic with low effort in every role, started from `v002`, ran on GitHub-hosted runners (`ubuntu-24.04`) with a limit in dollars, and are recorded unedited. The records hold the settings, the costs and the end of a round; what the improver and the checks did is from the logs of the runs. A try before them was cut off by the runner's time limit and has no record.

- *The first two rounds tested the harness more than the model.* The try before showed that the checks could not finish in the sandbox. In the first round ([record](rounds/r002.json)) some tests failed only because the settings named another model, so no change could pass. Both are corrected, and a round now starts only if the unchanged code passes its own checks.
- *With nothing to learn from, nothing is proposed.* In the second round ([record](rounds/r003.json)) the model passed every task that the improver could read about, so it made no proposal.
- *The third round proposed real changes, and the checks stopped them* ([record](rounds/r004.json)). The improver wanted the reviewer to go through every worked example of a task. That is a sensible idea after the failures it had read. But tests hold the exact wording of the reviewer's instructions, and no proposal may change a test. So no proposal reached a person, and no change was measured.
- *The improver does not know when to stop.* After that it kept proposing to change nothing, until its replies were used up. That cost little, but it is no useful end.

To reproduce: the settings of [`v002`](../versions/v002/harness.toml), committed, then `uv run harness improve --level code --study tiny` for the first two rounds and `--study eval` for the third.

# Results

Results are written by `harness eval` to this folder. Each table names the model and provider and shows the average tokens per run and how many attempts a task had (`max_attempts`; the tables without that column had one), and every trace starts with the provider, model and endpoint that produced it, so results from hosted models stay comparable when a model name later points elsewhere.

## Three runs of all 12 tasks, on slower machines

[`2026-12-25-harness-coder-bare+full.md`](2026-12-25-harness-coder-bare+full.md): the same model, all 12 tasks, three runs each, on GitHub's free Linux runners without a GPU. It checked that v2's agent loop, now on LangChain, does as well as v1's, so v1's loop ran the same tasks on the same kind of machine ([`2026-12-25-harness-coder-bare+full-v1-loop.md`](2026-12-25-harness-coder-bare+full-v1-loop.md)). Runs that passed:

| Harness | v2's loop | v1's loop |
|---|---|---|
| bare | 0 of 36 | 0 of 36 |
| full | 2 of 36 | 0 of 36 |

**What it shows.**

- *The new loop is no worse.* Both passes are fix-word-count. A difference of two runs is within noise.
- *The 4 of 4 below does not hold on a slow machine.* On the four tasks of that run, the full harness passed 2 of 12 with v2's loop and 0 of 12 with v1's. So the change of loop is not the reason. 22 of the 36 full runs with v2's loop ended at the limit of 8 minutes per session, and 12 at the limit of 25 steps. The run below averaged 7.9 minutes on a faster machine, so it was close to that limit too. How much is the machine and how much is luck, one run per task cannot tell.
- *The harness does not say "done" too early.* The bare model declared 34 of 36 runs done, and every one was wrong. With the full harness, 2 runs ended as done, and the hidden graders passed both.

## One run of four tasks

The run on a faster machine ([`2026-11-29-harness-coder-bare+full.md`](2026-11-29-harness-coder-bare+full.md)), qwen2.5-coder 3B with an 8,192-token context window, one run per task:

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

**What it shows.** The same 3B model fails every task on its own and passes every task inside the harness. The bare model stops early: it averages about five steps and declares the work done before the change is made or tested. Without checks nothing stops it, so the first plain-text reply ends the run. With the full harness it can't finish until ruff, mypy, pytest and the reviewer agree (or, for research, the citation check passes). It takes more steps to get there, and the hidden graders confirm the work.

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

**What the ablations show.**

- *Guides matter most.* Without `AGENTS.md` and the acceptance criteria, nothing passes. The model takes the most steps of any configuration (24.5 on average) and still fails fix-word-count, which every other configuration solves.
- *The harder code tasks fail as soon as any part is off.* slugify (an error in the hidden tests) and title-small-words (one hidden test failing) did not pass in any ablation.
- *The no-checks research pass is a weak one.* The model answered in a single step from memory, without fetching any page. The grader accepted it because the cited Wikipedia page holds the facts. With checks on, the citation check would have rejected a source the agent never read.
- *Reviewer and context reset can't be ranked yet.* Both pass only fix-word-count, and with one run per task a difference of one task is within noise.

**What it doesn't show yet.**

- *How much each part adds, reliably.* Each ablation ran once on 4 tasks. Ranking the parts needs `--repeat` and more tasks.
- *How it does on new tasks.* These 4 tasks are the ones the first eval run exposed problems on, and the harness was fixed against them ([#43](https://github.com/FarukValjevac/Harness-Lab/issues/43)). The other 8 tasks in the suite were not run.
- *How stable it is.* Each task ran once, and the full harness averaged 7.9 minutes against an 8-minute limit per session, so some passes were close to timing out. Expect some variance with `--repeat`.
- *A fair research comparison.* In the runs above, the model without guides was never told the `Sources:` answer format that the grader requires, so bare research failed on format, whatever the model knew. Runs from now on name the format in every research task, in every configuration; the results above are unchanged.
- *Whether the harness matters more than the model.* Only one model was tested. That claim needs a bigger model running bare as a baseline.
- *How often the reviewer approved.* After two rejections the reviewer lets the work through. The hidden graders still decide pass or fail, but the runs above don't record how often that happened. Runs from now on do: each time is a `review_passthrough` event in the trace, and the *Pass-throughs* column counts them per configuration.

To reproduce: `uv run harness eval --only bare,full --tasks fix-word-count,research-python,slugify,title-small-words`, and for the ablations `--only no-guides,no-checks,no-reviewer,no-reset` with the same tasks.

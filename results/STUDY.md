# The study: what each part adds, per model

> **WIP (work in progress):** three models, one of them measured in part. Read the differences with their noise: most are not much larger than it.

The question of v2 is whether a harness still matters when the model gets stronger, and which of its parts do. Every result links to its file in this folder, and the files have more detail.

## What each part adds

How many points of the pass rate the full harness has more than the harness without the part. ± is the noise of the difference (one standard deviation, from the repeated runs), and a difference below it says nothing. As a rough guide, one of twice the noise is probably real.

| Without | qwen2.5-coder 3B | Claude Haiku 5.5 | Claude Sonnet 5.6 |
|---|---|---|---|
| everything (`bare`) | +100, one run ([a]) | +15 ± 9 ([c]) | not measured in full ([e]) |
| guides (`no-guides`) | +100, one run ([a], [b]) | -3 ± 9 ([c]) | – |
| checks (`no-checks`) | +50, one run ([a], [b]) | +3 ± 7 ([d]) | – |
| reviewer (`no-reviewer`) | +75, one run ([a], [b]) | **+18 ± 9** ([d]) | – |
| context reset (`no-reset`) | +75, one run ([a], [b]) | +6 ± 9 ([d]) | – |

The columns can't be compared number by number. The 3B model did 4 easy tasks once, and the Claude models did the 11 held-out hard tasks, three times (Haiku) and twice (Sonnet), both with low effort.

**The 3B model.** On 29 November 2026 it passed 0 of 4 tasks without the harness and 4 of 4 with it, with one run per task ([a]). On 25 December 2026, on all 12 easy tasks with three runs each and on slower machines, it passed 0 of 36 runs without the harness and 2 of 36 with it ([f]); with v1's agent loop it was 0 of 36 both ways ([h]). In a second series the full harness passed 1 of 36, and the harness without one part between 0 and 4 of 36 ([g]). Most of the runs with the harness ended at the time or step limit. A model this small needs an easier task or a faster machine before its parts can be compared.

**Haiku.** The full harness passed more than the bare model, 27 of 33 runs against 22 of 33 ([c]). That is less than twice the noise, so it is a hint and not a finding. Three of the five extra passes come from the one research task; on code it was 24 of 30 against 22 of 30.

- *The reviewer adds the most of all parts,* by about twice the noise. Without it, 21 of 33 runs passed, and with it 27 of 33 ([d]). It rejects finished work with its reasons, and the model corrects it.
- *The checks matter most in research.* The one research task among the 11, `redirect-count`, passed every time with the checks on, 6 of 6 with the full harness, and 1 of 6 without them ([c], [d]). The judge gave most of the failed answers an A, so their facts and sources were right. The files don't say why they failed; it was probably the form, such as a paragraph without a citation or a quote that is not word for word ([more](../DATA.md)). For code the checks made no difference that shows.
- *The guides add nothing that shows* ([c]). The model can open `AGENTS.md` by itself, and probably does. What stands in that file matters a great deal, though: see [below](#versions-from-self-improvement).
- *The context reset* is within the noise ([d]).

**Sonnet.** It passed 21 of 22 runs without any harness ([e]), so these tasks leave almost nothing for a harness to add. With the harness it passed 7 of 7 before the limit ended the series, all on four tasks that it also passed without one ([e]). Whether a harness helps a model of this size needs harder or longer tasks.

## Dollars per passed task

What all runs of a configuration cost, failed ones included, divided by the runs that passed.

| Harness | Claude Haiku 5.5 | Claude Sonnet 5.6 |
|---|---|---|
| bare | $0.0340 ([c]) | $0.2101 ([e]) |
| full | $0.0336 ([c]), $0.0363 ([d]) | not measured in full |
| no-guides | $0.0324 ([c]) | – |
| no-checks | $0.0349 ([d]) | – |
| no-reviewer | $0.0322 ([d]) | – |
| no-reset | $0.0352 ([d]) | – |

- *With Haiku the harness costs about as much as it saves.* A run costs more with it, $0.0275 against $0.0227 ([c]), but more runs pass, so a passed task costs about the same with and without it.
- *Sonnet without a harness costs about six times as much per passed task* as Haiku in the full one ([c], [e]). It also passes more.
- *The 3B model has no price:* it ran on machines at no cost per token.

## Versions from self-improvement

| Version | What changed | Held-out tasks passed | Dollars per task | Verdict |
|---|---|---|---|---|
| `v001` | the start | 23% | $0.024 | |
| `v002` | one rule in `AGENTS.md`: enter a new module in the import rules | 86% | $0.029 | kept ([r001]) |

Both rows are from the same record, with Haiku in the full harness, two runs of each held-out task ([r001]). A task could have a second attempt there, and only one in the study. The [chart](rounds.svg) shows the versions too. Three later rounds on the harness's code made no new version ([r002](rounds/r002.json), [r003](rounds/r003.json), [r004](rounds/r004.json)).

For Haiku, this one rule did more than any part of the harness in the tables above. That also shows a weakness of the tasks: many were hard for this one reason, so the gain won't repeat elsewhere ([more](README.md#the-first-round-of-improvement)). The Claude columns above are from after it, and the 3B column is from before.

## What to keep in mind

- *Two files are not complete.* The limits in dollars ended the series in [c] and [e] early. Only configurations that ran in full are in the tables, except where the text says so.
- *The full harness was measured twice with Haiku,* once in [c] and once in [d], and passed 27 of 33 both times. For the Claude models each difference is taken within one file; for the 3B model it is between [a] and [b].
- *The hard tasks were picked with Haiku:* without the harness it failed each one at least twice in three tries, before `v002` ([how](../DATA.md#the-hard-tasks)). They say little about how often it fails in general, and they were not picked against Sonnet.
- *Eleven tasks are few,* and only one of them is research.

To run it again: the command is at the top of each file, the models are in [`study.toml`](../study.toml), and [docs/HARNESS.md](../docs/HARNESS.md#a-study-over-several-models) explains the measures. The runs in [c], [d] and [e] had `max_steps = 60`, `max_minutes = 15`, and `max_dollars = 0.15` for Haiku and `0.80` for Sonnet; these settings are not in the files.

[a]: 2026-11-29-harness-coder-bare+full.md
[b]: 2026-11-30-harness-coder-no-guides+no-checks+no-reviewer+no-reset.md
[c]: 2026-12-26-study-haiku.md
[d]: 2026-12-26-study-haiku-2.md
[e]: 2026-12-26-study-sonnet.md
[f]: 2026-12-25-harness-coder-bare+full.md
[g]: 2026-12-25-harness-coder-full+no-guides+no-checks+no-reviewer+no-reset.md
[h]: 2026-12-25-harness-coder-bare+full-v1-loop.md
[r001]: rounds/r001.json

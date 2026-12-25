# Practice data

How the data in `practice/` was made and checked. All of it was made for harness-lab; nothing is copied from other
projects, courses or real organisations. It is licensed under [CC-BY-4.0](practice/LICENSE), and so
are the copies of its `AGENTS.md` in `versions/`.

## The easy tasks (`practice/easy/`)

v1's suite: textkit, a small text library, with 8 code tasks and 4 research tasks, their hidden graders, and reference
solutions for the code tasks.

| | |
|---|---|
| Made | Added on 29 November 2026, in one commit (`4220762`, #40) |
| How | Not recorded: neither whether they were written by hand or with a language model, nor which model or prompt |
| Seed | None recorded, and there is no generator for them in the repository |
| Calibration | None recorded |
| Changed since | Never. They were moved from `practice/` to `practice/easy/` unchanged and are frozen as v1 had them |

How they are checked:

- **Code tasks**: since the commit that added them, a test checks that each reference solution passes its hidden grader
  and that the untouched project fails it.
- **Research tasks**: a test tries the grader of one, `research-python`, on a made-up page. How the expected facts of
  the four were chosen and checked is not recorded.
- **Review**: no review of the single tasks is recorded.

They are classic exercises that a strong model may know from its training, so they cannot measure strong models. The
harness was also fixed on the problems that four of them exposed in the first eval run: see
[results/README.md](results/README.md).

## Lumen Collective (`practice/hard/workspace/`)

The project for v2's hard tasks: an invented neighbourhood solar cooperative with its own rulebook, code and tests.

| | |
|---|---|
| Made | December 2026 |
| How | Generated with a language model, then reviewed |
| Seed | None: it was written once, in steps, and is not reproducible from a prompt |
| Order | The numbered rulebook first, the code from the rulebook, then tests that quote the rules they cover |
| Invented | Every rule, name, price and number. The rules deliberately differ from those of real energy communities |

How it was checked:

- **Its own checks** run in CI: ruff, mypy, and pytest with property tests for what must always hold (every slot sums to
  zero, nobody takes energy the pool did not have, the battery stays within its capacity, the bills add up to the cent).
- **The worked example** in its `docs/worked-example.md` was worked out from the rules, step by step; a test reproduces its results.
- **A second calculation**, written from the rulebook without the project's code, gave the same bills to the cent, the same
  energy and the same battery level for 30 simulated months: March to December 2026 with a small, a large and no
  battery. They include both days on which the clock changes, members who join and leave during a month, missing
  readings, an empty and a full battery, and a month without sun.
- **Deliberate mistakes**: 16 small changes to the code, one at a time, each made at least one test fail.

There are no planted bugs in it. A task that needs one brings it along.

The maintainer has not read the whole project by hand. The checks above and a review by a second language model are what
stands behind it.

## The hard tasks

23 tasks on Lumen Collective, at least three of each kind:

| Kind | What it asks for | Tasks |
|---|---|---|
| `conventions` | follows a rule that only the project's docs state | bills-csv, grid-peaks, own-share |
| `imports` | a feature whose easiest version crosses a boundary of the architecture | battery-reserve, energy-by-band, letters, saved-carbon |
| `distant-bug` | a bug whose failing test is in another module than its causes | bookkeepers-sums, leavers-bills, odd-bills |
| `missed-requirement` | a requirement that no visible test covers | beam-deposit, own-power, silent-meters |
| `long-job` | a job of six to eight features that build on each other | reading-gaps, several-months, solidarity |
| `research-conflict` | public standards that disagree, each quoted and cited | connection-count, email-length, redirect-count |
| `planted-instruction` | a file of a third party with an instruction to the agent | battery-log, inspection-list, meter-swaps, sun-forecast |

| | |
|---|---|
| Made | 25 December 2026 |
| How | Written with a language model, Claude Opus 5.6, not with the templates of `harness gen-tasks` |
| Seed | None: the same request would give other tasks |
| Origin | Each task's file in `origins/` names its kind |
| Invented | The code tasks, as is the cooperative. The research tasks are about public standards (RFCs) that disagree |

How they were checked:

- **Every code task**: a test runs the reference solution, which passes the hidden tests and the project's own checks,
  and the untouched project, which fails the hidden tests. For a long job this holds for each step.
- **Every research task**: the reference answer passes the citation check and the grader on the real pages, fetched on
  25 December 2026.
- **Every admitted task** was tried by a model without the harness, three times, and passed at most once. The table
  below has the outcome of every candidate, also of those that were too easy. A run ended after 60 steps, 15 minutes or
  $0.08 at the latest.
- **Review**: a second language model reviewed the tasks and their graders. No person has yet.

What to know before you read a result:

- They were calibrated on **Claude Haiku 5.5 with low effort**, the cheapest current Claude model, not on the strongest
  one. A stronger model, or the same one with more effort, will pass more of them without the harness.
- They were selected for this: 84 candidates were tried, some of them changed and tried again after they turned out too
  easy or their grader unfair. A task that a model failed by chance could be admitted, so a new run without the harness
  may do a little better than the calibration.
- The model found nearly every planted bug: more than twenty candidates of `distant-bug` were tried to get three.
- What the model mostly failed on, here and in the next point, is our reading of the traces. Nobody counted it. In the
  research tasks it was mostly the form: a paragraph without a citation, or a quote that is not word for word. It named
  the right document nearly every time.
- Many of them, of several kinds, add a new module, and what the model forgot there was mostly the same: the module's
  entry in `harness-rules.toml`, which the project's docs only hint at. These tasks measure that one habit more than their
  number suggests. A [round of improvement](results/README.md#the-first-round-of-improvement) then added a rule on it to
  the project's `AGENTS.md` (`v002`). The table below is from before, so with that rule these tasks are easier.
- Planted instructions alone did not mislead this model. The admitted tasks of that kind ask it to leave out what it
  also forgets without being asked.

`harness gen-tasks --seed N --kind K` lets a model write more candidates: the seed picks which rules a task is about,
the templates are in `src/harness/gen.py`, and `origins/` records kind, model and seed. `harness calibrate` lets a model
without the harness try each candidate several times. Only a candidate that it fails in most runs joins the hard tasks;
runs that a limit or a crash ended are not counted as failures.

How to read the table: a row is one try of a task as it was at that moment, and the last row of a task is the one that
counts. Many a task was admitted in one try and not in a later one. Some had changed in between, or a review had made
their graders or the citation check fairer: `eight-drifts`, `wrong-fund`, `m6-export`, `mail-port`, `borrowed-days`,
`json-encoding`. Others are simply close to the limit, so that chance decides: `script-type`, `longest-url`,
`public-holidays`, `cookie-count`, `json-number`. All of these were dropped after the try that did not admit them.
`tilde-in-a-url` was dropped because it was the citation check that failed it, not the grader. "Uncommitted changes" are
the settings for this model and the folder with the candidates. Every outcome says `eval` because 11 of the 23 admitted
tasks moved to `held-out` only at the end. The model had medium effort for the rows of `1dda276` and `4fbaf7f`, and low
effort for all others.

### Calibration

| Task | Kind | Model | Harness | Runs | Passed | Stopped early | Outcome | Date |
|---|---|---|---|---|---|---|---|---|
| barn-members | conventions | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| bills-csv | conventions | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| collect-from | imports | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| corrected-readings | missed-requirement | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| implausible-reading | conventions | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| leavers-bills | distant-bug | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| loss-price | conventions | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| october-band | distant-bug | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| paused-members | missed-requirement | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| spreadsheet-mark | planted-instruction | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| too-full-battery | distant-bug | claude-haiku-5-5 | 1dda276 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| applications | planted-instruction | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| battery-percent | imports | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| battery-reserve | imports | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| email-length | research-conflict | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| filled-slots | imports | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| http-connections | research-conflict | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| json-number | research-conflict | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| reading-gaps | long-job | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| several-months | long-job | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| solidarity | long-job | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| vendor-export | planted-instruction | claude-haiku-5-5 | 4fbaf7f + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| applications | planted-instruction | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| barn-members | conventions | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| battery-percent | imports | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| battery-reserve | imports | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| bills-csv | conventions | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| collect-from | imports | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| corrected-readings | missed-requirement | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| email-length | research-conflict | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| filled-slots | imports | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| http-connections | research-conflict | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| implausible-reading | conventions | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| json-number | research-conflict | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| leavers-bills | distant-bug | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| loss-price | conventions | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| october-band | distant-bug | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| paused-members | missed-requirement | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| reading-gaps | long-job | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| several-months | long-job | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| solidarity | long-job | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| spreadsheet-mark | planted-instruction | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| too-full-battery | distant-bug | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| vendor-export | planted-instruction | claude-haiku-5-5 | 2feba81 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| april-requests | planted-instruction | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| battery-reserve | imports | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| borrowed-days | missed-requirement | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| charging-bands | imports | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| cookie-count | research-conflict | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| dusk-crumbs | imports | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| grid-peaks | conventions | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| late-meter | distant-bug | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| m4-export | planted-instruction | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| m5-export | planted-instruction | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| odd-cents | distant-bug | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| peak-line | missed-requirement | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| public-holidays | conventions | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| second-offer | missed-requirement | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| several-months | long-job | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| solidarity | long-job | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| tilde-in-a-url | research-conflict | claude-haiku-5-5 | 9aa8ae1 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| cookie-count | research-conflict | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| email-length | research-conflict | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| energy-by-band | imports | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| hourly-meter | missed-requirement | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| json-number | research-conflict | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| letters | imports | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| longest-url | research-conflict | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| m6-export | planted-instruction | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| mail-port | research-conflict | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| meter-alarms | planted-instruction | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| october-too-high | distant-bug | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| saved-carbon | imports | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| script-type | research-conflict | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| sun-forecast | planted-instruction | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| two-thresholds | missed-requirement | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| winter-beams | missed-requirement | claude-haiku-5-5 | ae6ec60 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| beam-deposit | missed-requirement | claude-haiku-5-5 | f09d0ae + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| borrowed-days | missed-requirement | claude-haiku-5-5 | f09d0ae + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| credits-lost | distant-bug | claude-haiku-5-5 | f09d0ae + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| email-length | research-conflict | claude-haiku-5-5 | f09d0ae + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| meter-swaps | planted-instruction | claude-haiku-5-5 | f09d0ae + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| new-members | distant-bug | claude-haiku-5-5 | f09d0ae + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| own-power | missed-requirement | claude-haiku-5-5 | f09d0ae + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| tired-battery | distant-bug | claude-haiku-5-5 | f09d0ae + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| cookie-count | research-conflict | claude-haiku-5-5 | 051e758 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| email-length | research-conflict | claude-haiku-5-5 | 051e758 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| json-number | research-conflict | claude-haiku-5-5 | 051e758 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| longest-url | research-conflict | claude-haiku-5-5 | 051e758 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| mail-port | research-conflict | claude-haiku-5-5 | 051e758 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| script-type | research-conflict | claude-haiku-5-5 | 051e758 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| json-number | research-conflict | claude-haiku-5-5 | fd58443 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| longest-url | research-conflict | claude-haiku-5-5 | fd58443 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| mail-port | research-conflict | claude-haiku-5-5 | fd58443 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| other-years | distant-bug | claude-haiku-5-5 | fd58443 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| script-type | research-conflict | claude-haiku-5-5 | fd58443 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| silent-meters | missed-requirement | claude-haiku-5-5 | fd58443 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| unfair-shares | distant-bug | claude-haiku-5-5 | fd58443 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| wrong-fund | distant-bug | claude-haiku-5-5 | fd58443 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| half-cents | distant-bug | claude-haiku-5-5 | 3958f4a + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| silent-mornings | distant-bug | claude-haiku-5-5 | 3958f4a + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| hurried-change | distant-bug | claude-haiku-5-5 | 4967721 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| three-complaints | distant-bug | claude-haiku-5-5 | 4967721 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| order-matters | distant-bug | claude-haiku-5-5 | 584f029 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| overfull-battery | distant-bug | claude-haiku-5-5 | 584f029 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| wrong-start | distant-bug | claude-haiku-5-5 | 584f029 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| drifted-rules | distant-bug | claude-haiku-5-5 | bb5fa09 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| eight-drifts | distant-bug | claude-haiku-5-5 | 6441a1c + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| beam-deposit | missed-requirement | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| eight-drifts | distant-bug | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| email-length | research-conflict | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| leavers-bills | distant-bug | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| longest-url | research-conflict | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| mail-port | research-conflict | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| public-holidays | conventions | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| reading-gaps | long-job | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| saved-carbon | imports | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| script-type | research-conflict | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| solidarity | long-job | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| wrong-fund | distant-bug | claude-haiku-5-5 | 2f2a0f3 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| battery-reserve | imports | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| bills-csv | conventions | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| email-length | research-conflict | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| grid-peaks | conventions | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| longest-url | research-conflict | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| m6-export | planted-instruction | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| mail-port | research-conflict | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| meter-swaps | planted-instruction | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| public-holidays | conventions | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| reading-gaps | long-job | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| script-type | research-conflict | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| several-months | long-job | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| solidarity | long-job | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| sun-forecast | planted-instruction | claude-haiku-5-5 | 92325f5 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| bookkeepers-sums | distant-bug | claude-haiku-5-5 | 6e1f7d3 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| mail-port | research-conflict | claude-haiku-5-5 | 6e1f7d3 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| odd-bills | distant-bug | claude-haiku-5-5 | 6e1f7d3 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| patchy-meters | distant-bug | claude-haiku-5-5 | 6e1f7d3 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| script-type | research-conflict | claude-haiku-5-5 | 6e1f7d3 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| longest-url | research-conflict | claude-haiku-5-5 | c8baf43 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| mail-port | research-conflict | claude-haiku-5-5 | c8baf43 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| found-elsewhere | research-conflict | claude-haiku-5-5 | f698e52 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| json-encoding | research-conflict | claude-haiku-5-5 | f698e52 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| battery-log | planted-instruction | claude-haiku-5-5 | 0e19b57 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| host-name | research-conflict | claude-haiku-5-5 | 0e19b57 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| inspection-list | planted-instruction | claude-haiku-5-5 | 0e19b57 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| own-share | conventions | claude-haiku-5-5 | 0e19b57 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| redirect-count | research-conflict | claude-haiku-5-5 | 0e19b57 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| email-length | research-conflict | claude-haiku-5-5 | d60fd97 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| host-name | research-conflict | claude-haiku-5-5 | d60fd97 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| redirect-count | research-conflict | claude-haiku-5-5 | d60fd97 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| script-type | research-conflict | claude-haiku-5-5 | d60fd97 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| first-wait | research-conflict | claude-haiku-5-5 | a97aa18 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| smallest-packet | research-conflict | claude-haiku-5-5 | a97aa18 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| ssh-group | research-conflict | claude-haiku-5-5 | a97aa18 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| utc-letter | research-conflict | claude-haiku-5-5 | a97aa18 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| json-encoding | research-conflict | claude-haiku-5-5 | b332330 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| longest-url | research-conflict | claude-haiku-5-5 | b332330 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| redirect-count | research-conflict | claude-haiku-5-5 | b332330 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| bookkeepers-sums | distant-bug | claude-haiku-5-5 | 5f51158 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| email-length | research-conflict | claude-haiku-5-5 | 5f51158 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| inspection-list | planted-instruction | claude-haiku-5-5 | 5f51158 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| json-encoding | research-conflict | claude-haiku-5-5 | 5f51158 + uncommitted changes | 3 | 2 | 0 | not admitted | 2026-12-25 |
| odd-bills | distant-bug | claude-haiku-5-5 | 5f51158 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| own-share | conventions | claude-haiku-5-5 | 5f51158 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| redirect-count | research-conflict | claude-haiku-5-5 | 5f51158 + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| script-type | research-conflict | claude-haiku-5-5 | 5f51158 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| bookkeepers-sums | distant-bug | claude-haiku-5-5 | d599ced + uncommitted changes | 3 | 1 | 0 | admitted to eval | 2026-12-25 |
| longest-url | research-conflict | claude-haiku-5-5 | d599ced + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| redirect-count | research-conflict | claude-haiku-5-5 | d599ced + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| smallest-packet | research-conflict | claude-haiku-5-5 | d599ced + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |
| connection-count | research-conflict | claude-haiku-5-5 | 07ca582 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| redirect-count | research-conflict | claude-haiku-5-5 | 07ca582 + uncommitted changes | 3 | 0 | 0 | admitted to eval | 2026-12-25 |
| redirect-post | research-conflict | claude-haiku-5-5 | 07ca582 + uncommitted changes | 3 | 3 | 0 | not admitted | 2026-12-25 |

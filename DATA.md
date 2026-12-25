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

The maintainer still reads the project through by hand before the first task is built on it.

## The hard tasks

Not made yet. `harness gen-tasks --seed N --kind K` lets a model write candidates: the seed picks which rules a task is
about, the templates are in `src/harness/gen.py`, and each task's file in `origins/` records its kind, model and seed. The
same seed gives the same request, but a real model may answer it differently each time. This file will say how each set was
made and who reviewed it.

`harness calibrate` lets a model without the harness try each candidate several times. Only a candidate that it fails in
most runs joins the hard tasks; runs that a limit or a crash ended are not counted as failures. The outcome of every
candidate that had all its runs, admitted or not, is added to a table here.

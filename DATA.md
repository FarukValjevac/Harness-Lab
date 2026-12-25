# Practice data

How the data in `practice/` was made and checked. All of it was made for harness-lab; nothing is copied from other
projects, courses or real organisations.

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

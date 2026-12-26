# lumen

The software of Lumen Collective, a neighbourhood solar cooperative: it reads the members' meters every 15 minutes,
settles who gave and took how much energy, and bills every member once a month. Python 3.12, src layout, standard
library only.

**The cooperative's rules are its own.** They differ from what you may know about energy communities, so never guess
one: read the rule, then write the code. Every rule has a number (R5.2), and code and tests quote it.

## Rulebook, in `docs/`

- `rules-1-time.md`: units, slots, the days on which the clock changes
- `rules-2-members.md`: kinds, beams, joining and leaving, thirds of a month
- `rules-3-metering.md`: readings, missing readings, surplus, need and crumbs
- `rules-4-pool.md`: settling a slot, the two ways of sharing, the six flows
- `rules-5-battery.md`: charging, losses, rights to the battery's energy
- `rules-6-tariff.md`: bands, prices, fees
- `rules-7-billing.md`: lines, rounding, balances, the pool's money
- `worked-example.md`: one month worked out step by step, also a test

## Other docs

- `architecture.md`: the modules, their layers and what may import what (read it before you add an import)
- `conventions.md`: how code, errors and tests are written here (read it before you add code)
- `files.md`: the input files and the commands

## Rules for every change

- Money is an integer of cents and energy an integer of Wh. No `float`, no `Decimal`, no `/`.
- Money is rounded only in `billing.round_line`, energy only in `sharing.py` and `battery.py`.
- The tariff never imports billing. All import rules are in `harness-rules.toml`.
- When you add a new module, enter it in `harness-rules.toml`: add its name to `must_not_import` of every module that
  may not import it, as `architecture.md` says by layer, and check that the import rules pass.
- A changed rule changes its document, the code and a test together.

Checks: `pytest -q`, `ruff check .`, `ruff format --check .`, `mypy .` (with uv: `uv run pytest -q` and so on).

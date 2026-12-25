# Architecture

A month runs through the layers from top to bottom. A module imports only from its own layer or one above, and
only what the table lists.

| Layer | Module | Subject | May import (from `lumen`) |
|---|---|---|---|
| Domain | `units` | Wh, cents, millicents, rounding one amount | nothing |
| | `clock` | days, slots, clock times, months | nothing |
| | `flows` | the six flows | nothing |
| | `sharing` | equal parts, split by weight | `units` |
| | `members` | members, active days, thirds, beam-days | `clock` |
| Energy | `metering` | readings, filling gaps, surplus and need | `units`, `clock`, `members` |
| | `battery` | what the battery accepts, loses and offers | `units`, `members` |
| | `settlement` | settling a slot, a day, a month | domain, `metering`, `battery` |
| Prices | `tariff` | bands, prices, fees | domain, except `sharing` |
| Money | `billing` | lines, rounding, balances | domain, `settlement`, `tariff` |
| | `statement` | the pool's money | `units`, `billing` |
| Whole month | `closing` | readings in, bills out | all of the above |
| Edges | `files` | reading TOML and CSV | `units`, `clock`, `members`, `metering`, `battery` |
| | `report` | writing text | domain, except `sharing`; `settlement`, `tariff`, `billing`, `statement` |
| | `cli` | the commands | everything |

`harness-rules.toml` holds the same rules for the import check. Import names from their module (`from lumen.clock
import Month`), never `from lumen import clock` or `from .clock import Month`: the check sees only the first form. Ruff
refuses relative imports.

## Why it is built this way

- **Energy before money.** Settlement knows no prices, so a new price can never change who gets how much energy.
- **Tariff before billing.** The tariff answers "what does this cost in this slot". What a member's month adds up to,
  how it is rounded and when it is due are billing's.
- **One place for each arithmetic.** Splitting Wh between members happens only in `sharing`. Rounding money happens
  only in `billing.round_line`, which uses `units.round_to_cents`.
- **State is passed, not kept.** The battery's level and the members' balances go into a month and come out of it
  (`Cooperative`, `ClosedMonth.level`, `Bill.carried_out`). No module remembers anything.

## Where a change goes

| Change | Module |
|---|---|
| A price, a band, a fee | `tariff` |
| A new kind of member | `members`, then its fee in `tariff` and its readings in `metering` |
| Who gets how much energy | `settlement`, with the arithmetic in `sharing` |
| What the battery keeps or gives | `battery` |
| A new line on the bill | `billing.Line`; `statement` and `report` follow it |

# Files and commands

## The cooperative: a TOML file

```toml
[battery]
capacity_wh = 10000
limit_wh = 1500
level_wh = 500          # at the start of the month

[[members]]
id = "ada"
name = "Ada Quill"
kind = "roof"           # or "hearth"
beams = 3
joined = 2025-06-01
left = 2026-08-31       # optional
carried = -120          # optional: cents carried over from the last bill
```

## The readings: a CSV file

```csv
member,day,slot,produced_wh,used_wh
ada,2026-03-03,48,3000,400
```

One row per member, day and slot, in any order. Days of other months may be in the file; they are checked but not
used. R3.2 says which rows are refused, R3.3 what happens when one is missing.

## Commands

| Command | Prints |
|---|---|
| `python -m lumen bills COOPERATIVE READINGS 2026-03` | every member's bill; `--member ada` for one |
| `python -m lumen statement COOPERATIVE READINGS 2026-03` | each line over all bills, the grid's part, the fund's part |
| `python -m lumen day COOPERATIVE READINGS 2026-03-29` | one settled day, a row for each slot |

From a checkout, put `src` on the path: `PYTHONPATH=src python -m lumen ...`.

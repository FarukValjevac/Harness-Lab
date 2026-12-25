# Worked example: March 2026

One small month, worked out step by step from the rules. `tests/test_worked_example.py` reproduces the settled slots, every
line in cents, the balances and the pool's money.

## The cooperative

The battery has a capacity of 10,000 Wh, a limit of 1,500 Wh and starts at 500 Wh.

| Member | Kind | Beams | Joined | Active in March | Thirds (R2.8) | Beam-days (R2.9) | Carried in |
|---|---|---|---|---|---|---|---|
| ada | roof | 3 | long ago | 1 to 31, 31 days | 3 | 93 | −60 |
| bo | hearth | 1 | long ago | 1 to 31, 31 days | 3 | 31 | 150 |
| cleo | roof | 2 | 10 March | 11 to 31, 21 days (R2.4) | 2 | 42 | 0 |

All meters read 0 all month, except for these readings (produced / used, in Wh):

| Slot | ada | bo | cleo |
|---|---|---|---|
| A: Tuesday 3 March, slot 48 | 3000 / 400 | 0 / 687 | 0 / 900 |
| B: Thursday 12 March, slot 76 | 0 / 900 | 0 / 300 | 0 / 1200 |
| C: Sunday 15 March, slot 68 | 0 / 400 | 0 / 253 | 600 / 95 |
| D: Sunday 29 March, slot 9 | 0 / 0 | 0 / 1000 | 0 / 0 |
| E: Monday 30 March, slot 40 | 0 / 5 | 0 / 0 | 109 / 100 |
| F: Tuesday 31 March, slot 50 | 1000 / 0 | 0 / 100 | 501 / 0 |

## Settling the slots

**A, 12:00, sun.** cleo is not active yet, so her reading does not count (R2.6). ada has a surplus of 2600, bo a need
of 687. The pool shares 687 (R4.1) and 1913 is left. The battery accepts the smallest of 1913, the limit 1500 and 9500
× 10 / 9 = 10555 (R5.2): 1500. It loses 150 (R5.3), so its level rises by 1350 to 1850. The last 413 go to the grid.

**B, 19:00, dusk.** Nobody has a surplus. The offer is the smaller of 1850 and 1500 (R5.4): 1500. The six beams give
ada a right to 750, bo to 250 and cleo to 500 (R5.5). All need more than that and buy the rest: ada 150, bo 50 and
cleo 700. The level falls to 350.

**C, 17:00, sun, because Sundays have no dusk (R6.3).** cleo has a surplus of 505; ada needs 400 and bo 253. In equal
parts (R4.4) bo comes first: 505 / 2 = 252. ada gets the other 253. That leaves ada 147 and bo 1 short. The offer is
350, with rights of 175 for ada, 58 for bo and 116 for cleo. ada takes 147 and bo takes 1. The level falls to 202.

**D, 03:15, dawn, because it is in the bridge hour (R6.4).** bo needs 1000. The offer is 202 and bo's right one sixth
of it: 33. ada and cleo do not use their rights, but bo cannot have them (R5.6) and buys 967. The level falls to 169.

**E, 10:00, sun.** cleo's surplus of 9 is a crumb and counts as 0 (R3.6). ada needs 5, has a right to 84 and takes 5.
The level falls to 164.

**F, 12:30, sun.** The surpluses are 1000 (ada) and 501 (cleo), and bo needs 100. By weight (R4.6) ada's part of the
100 is 66 and cleo's 33; the Wh left over goes to ada, who has the larger surplus: 67. The other 1401 all go to the
battery: 933 from ada and 468 from cleo. It loses 140, and the level rises by 1261 to 1425.

## Adding up the month

The losses are 150 + 140 = 290 Wh. By beam-days (93, 31 and 42, together 166) the parts are 162, 54 and 73; the Wh
left over goes to ada: 163.

Each cell is Wh × price in millicents, added up, then the rounded cents (R7.5). Credits are negative.

| Line | ada | bo | cleo | Pool total |
|---|---|---|---|---|
| pool taken | 253 × 12 = 3036: 3, **then 4** | 1039 × 12 = 12468: 12 | 0 | 15504: 16 |
| battery taken | 750 × 24 + 152 × 19 = 20888: 21 | 250 × 24 + 1 × 19 + 33 × 25 = 6844: 7 | 500 × 24 = 12000: 12 | 39732: 40 |
| grid bought | 150 × 39 = 5850: 6 | 50 × 39 + 967 × 34 = 34828: 35 | 700 × 39 = 27300: 27 | 67978: 68 |
| losses | 163 × 15 = 2445: 2 | 54 × 15 = 810: 1 | 73 × 15 = 1095: 1 | 4350: 4 |
| pool given | 754 × 9 = 6786: −7 | 0 | 538 × 9 = 4842: −5 | 11628: −12 |
| battery given | 2433 × 8 = 19464: −19 | 0 | 468 × 8 = 3744: −4 | 23208: −23 |
| grid sold | 413 × 3 = 1239: −1 | 0 | 0 | 1239: −1 |
| fee | 3 × (150 + 3 × 30) = 720 | 3 × (90 + 30) = 360 | 2 × (150 + 2 × 30) = 420 | 1500 |

On the first line the members' cents are 3 + 12 = 15, but the pool total is 16. In the cent round (R7.6) the missing
cent goes to ada, who has the most beams. cleo's line is 0, so she would not be asked.

## The bills

| | ada | bo | cleo |
|---|---|---|---|
| Sum of the lines | 726 | 415 | 451 |
| Carried in | −60 | 150 | 0 |
| Balance | 666 | 565 | 451 |
| Due (R7.8) | 666 | 565 | 0 |
| Carried out | 0 | 0 | 451 |

The bills' lines add up to 1592 cents. Of that, 68 − 1 = 67 go to the grid and 1525 to the fund (R7.11).

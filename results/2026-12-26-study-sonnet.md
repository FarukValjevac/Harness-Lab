# Study · sonnet · 2026-12-26

2 configurations × 11 tasks × 2, for each worker model.

- Command: `harness study --models sonnet --split held-out --repeat 2 --only bare,full --limit-usd 8 --workers 3`
- Machine: Linux x86_64, 4 CPUs
- Not complete: paused after 29 runs: the limit of $8 has no room for more runs ($5.51 spent). A dash stands for what did not run in full.

## What each part adds

Points of the pass rate that the full harness has more than the harness without the part. ± is the noise of the difference (one standard deviation, from the repeated runs); a smaller difference may be chance.

| Without | sonnet |
|---|---|
| Guides, CheckGate, CitationGuard, Reviewer, ContextReset (`bare`) | – |

## Passed, and dollars per passed task

| Harness | sonnet |
|---|---|
| bare | 95% · $0.2101 |
| full | – · – |


## sonnet · claude-sonnet-5-6 via anthropic · 2026-12-26 · split held-out · 3 runs at once

Harness version: 9de4215 + uncommitted changes

| Role | Provider | Model | Endpoint |
|---|---|---|---|
| worker | anthropic | claude-sonnet-5-6 | https://api.anthropic.com/v1 |
| reviewer | anthropic | claude-sonnet-5-6 | https://api.anthropic.com/v1 |
| improver | anthropic | claude-sonnet-5-6 | https://api.anthropic.com/v1 |
| judge | anthropic | claude-haiku-5-5 | https://api.anthropic.com/v1 |
| screener | anthropic | claude-sonnet-5-6 | https://api.anthropic.com/v1 |

Averages per run; every task counts the same:

| Harness | Passed | Code | Research | Without a person | Cost | Tokens | Model calls | Steps | Time | Judge (0 to 3) | Judge cost | Pass-throughs (total) | Max attempts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| bare | **21/22** (95% ± 6%) | 19/20 | 2/2 | 100% ± 0% | $0.2006 ± $0.0025 | 153,779 ± 11,876 | 9.1 ± 0.4 | 9.1 ± 0.4 | 1.9 min ± 0.1 min | 3.00 ± 0.00 | $0.0000 ± $0.0000 | 0 | 1 |
| full | **7/7** (100%) | 7/7 | – | 100% | $0.1997 | 149,672 | 8.1 | 6.8 | 2.1 min | unknown | $0.0000 | 0 | 1 |

± is the noise: how far the average over one run of each task moves by chance (one standard deviation, from the repeated runs).
The noise is unknown where no ± is shown: a task ran only once. `--repeat N` measures it.
The judge graded the answers to tasks with a reference answer: A = 3, B = 2, C = 1, F = 0.

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| bookkeepers-sums | ✓✓ | ✓✓ |
| energy-by-band | ✓✓ | ✓✓ |
| grid-peaks | ✓✓ | ✓✓ |
| inspection-list | ✓✓ | ✓ |
| letters | ✓✓ |  |
| odd-bills | ✓✓ |  |
| own-power | ✓✓ |  |
| redirect-count | ✓✓ AA |  |
| several-months | ✓✗ |  |
| silent-meters | ✓✓ |  |
| sun-forecast | ✓✓ |  |

Totals of all runs:

| Harness | Task | Passed | Without a person | Cost | Tokens | Model calls | Steps | Time | Judge cost |
|---|---|---|---|---|---|---|---|---|---|
| bare | bookkeepers-sums | 2/2 | 2/2 | $0.5324 | 356,648 | 11.0 | 11.0 | 6.5 min | $0.0000 |
| bare | energy-by-band | 2/2 | 2/2 | $0.3004 | 207,574 | 12.0 | 12.0 | 3.2 min | $0.0000 |
| bare | grid-peaks | 2/2 | 2/2 | $0.2323 | 179,631 | 13.0 | 13.0 | 2.3 min | $0.0000 |
| bare | inspection-list | 2/2 | 2/2 | $0.2137 | 130,650 | 10.0 | 10.0 | 1.9 min | $0.0000 |
| bare | letters | 2/2 | 2/2 | $0.2549 | 182,221 | 11.0 | 11.0 | 2.0 min | $0.0000 |
| bare | odd-bills | 2/2 | 2/2 | $0.4459 | 499,543 | 15.0 | 15.0 | 4.2 min | $0.0000 |
| bare | own-power | 2/2 | 2/2 | $0.2131 | 155,542 | 12.0 | 12.0 | 1.9 min | $0.0000 |
| bare | redirect-count | 2/2 | 2/2 | $0.1470 | 138,851 | 12.0 | 12.0 | 0.7 min | $0.0011 |
| bare | several-months | 1/2 | 2/2 | $1.6385 | 1,236,070 | 83.0 | 83.0 | 13.7 min | $0.0000 |
| bare | silent-meters | 2/2 | 2/2 | $0.2261 | 193,262 | 13.0 | 13.0 | 2.3 min | $0.0000 |
| bare | sun-forecast | 2/2 | 2/2 | $0.2079 | 103,153 | 9.0 | 9.0 | 2.0 min | $0.0000 |
| bare | **all** | 21/22 | 22/22 | $4.4124 | 3,383,145 | 201.0 | 201.0 | 40.8 min | $0.0011 |
| full | bookkeepers-sums | 2/2 | 2/2 | $0.5154 | 307,029 | 12.0 | 10.0 | 4.9 min | $0.0000 |
| full | energy-by-band | 2/2 | 2/2 | $0.4608 | 420,839 | 19.0 | 16.0 | 4.7 min | $0.0000 |
| full | grid-peaks | 2/2 | 2/2 | $0.2526 | 184,654 | 14.0 | 12.0 | 3.0 min | $0.0000 |
| full | inspection-list | 1/1 | 1/1 | $0.1844 | 142,427 | 10.0 | 8.0 | 2.0 min | $0.0000 |
| full | **all** | 7/7 | 7/7 | $1.4132 | 1,054,949 | 55.0 | 46.0 | 14.7 min | $0.0000 |

</details>

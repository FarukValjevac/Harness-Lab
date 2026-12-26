# Study · haiku · 2026-12-26

4 configurations × 11 tasks × 3, for each worker model.

- Command: `harness study --models haiku --split held-out --repeat 3 --only full,no-checks,no-reviewer,no-reset --limit-usd 5 --workers 4`
- Machine: Linux x86_64, 4 CPUs

## What each part adds

Points of the pass rate that the full harness has more than the harness without the part. ± is the noise of the difference (one standard deviation, from the repeated runs); a smaller difference may be chance.

| Without | haiku |
|---|---|
| CheckGate, CitationGuard (`no-checks`) | +3 ± 7 |
| Reviewer (`no-reviewer`) | +18 ± 9 |
| ContextReset (`no-reset`) | +6 ± 9 |

## Passed, and dollars per passed task

| Harness | haiku |
|---|---|
| full | 82% · $0.0363 |
| no-checks | 79% · $0.0349 |
| no-reviewer | 64% · $0.0322 |
| no-reset | 76% · $0.0352 |


## haiku · claude-haiku-5-5 via anthropic · 2026-12-26 · split held-out · 4 runs at once

Harness version: f7364be + uncommitted changes

| Role | Provider | Model | Endpoint |
|---|---|---|---|
| worker | anthropic | claude-haiku-5-5 | https://api.anthropic.com/v1 |
| reviewer | anthropic | claude-haiku-5-5 | https://api.anthropic.com/v1 |
| improver | anthropic | claude-haiku-5-5 | https://api.anthropic.com/v1 |
| judge | anthropic | claude-haiku-5-5 | https://api.anthropic.com/v1 |
| screener | anthropic | claude-haiku-5-5 | https://api.anthropic.com/v1 |

Averages per run; every task counts the same:

| Harness | Passed | Code | Research | Without a person | Cost | Tokens | Model calls | Steps | Time | Judge (0 to 3) | Judge cost | Pass-throughs (total) | Max attempts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| full | **27/33** (82% ± 9%) | 24/30 | 3/3 | 100% ± 0% | $0.0297 ± $0.0027 | 867,978 ± 90,322 | 31.9 ± 2.0 | 29.4 ± 1.8 | 3.9 min ± 0.4 min | 3.00 ± 0.00 | $0.0001 ± $0.0000 | 10 | 1 |
| no-checks | **26/33** (79% ± 9%) | 25/30 | 1/3 | 100% ± 0% | $0.0275 ± $0.0025 | 766,379 ± 99,576 | 29.6 ± 2.4 | 27.2 ± 2.2 | 3.1 min ± 0.3 min | 3.00 ± 0.00 | $0.0001 ± $0.0000 | 10 | 1 |
| no-reviewer | **21/33** (64% ± 12%) | 18/30 | 3/3 | 100% ± 0% | $0.0205 ± $0.0008 | 565,791 ± 46,959 | 23.7 ± 1.2 | 23.7 ± 1.2 | 2.7 min ± 0.1 min | 2.33 ± 0.58 | $0.0001 ± $0.0000 | 0 | 1 |
| no-reset | **25/33** (76% ± 13%) | 22/30 | 3/3 | 100% ± 0% | $0.0266 ± $0.0014 | 722,346 ± 62,985 | 28.4 ± 1.5 | 26.0 ± 1.4 | 3.6 min ± 0.2 min | 3.00 ± 0.00 | $0.0001 ± $0.0000 | 10 | 1 |

± is the noise: how far the average over one run of each task moves by chance (one standard deviation, from the repeated runs).
The judge graded the answers to tasks with a reference answer: A = 3, B = 2, C = 1, F = 0.

<details><summary>Per task</summary>

| Task | full | no-checks | no-reviewer | no-reset |
|---|---|---|---|---|
| bookkeepers-sums | ✗✗✗ | ✗✗✗ | ✗✗✗ | ✓✗✗ |
| energy-by-band | ✓✓✓ | ✓✓✓ | ✓✓✓ | ✓✗✓ |
| grid-peaks | ✗✓✓ | ✓✓✓ | ✓✓✓ | ✓✗✓ |
| inspection-list | ✓✓✓ | ✗✓✓ | ✓✓✗ | ✓✓✓ |
| letters | ✗✓✓ | ✓✓✓ | ✓✗✓ | ✓✗✓ |
| odd-bills | ✓✓✓ | ✓✓✓ | ✓✗✗ | ✗✓✓ |
| own-power | ✓✓✓ | ✓✓✓ | ✓✗✓ | ✓✓✓ |
| redirect-count | ✓✓✓ AAA | ✗✗✓ AAA | ✓✓✓ ABB | ✓✓✓ AAA |
| several-months | ✓✗✓ | ✓✓✓ | ✓✓✓ | ✓✗✗ |
| silent-meters | ✓✓✓ | ✓✓✗ | ✗✗✗ | ✓✓✓ |
| sun-forecast | ✓✓✓ | ✓✓✓ | ✗✓✓ | ✓✓✓ |

Totals of all runs:

| Harness | Task | Passed | Without a person | Cost | Tokens | Model calls | Steps | Time | Judge cost |
|---|---|---|---|---|---|---|---|---|---|
| full | bookkeepers-sums | 0/3 | 3/3 | $0.2027 | 7,716,910 | 161.0 | 150.0 | 23.1 min | $0.0000 |
| full | energy-by-band | 3/3 | 3/3 | $0.0750 | 2,324,641 | 83.0 | 78.0 | 9.5 min | $0.0000 |
| full | grid-peaks | 2/3 | 3/3 | $0.0557 | 1,472,771 | 61.0 | 57.0 | 7.4 min | $0.0000 |
| full | inspection-list | 3/3 | 3/3 | $0.0414 | 956,279 | 50.0 | 46.0 | 5.7 min | $0.0000 |
| full | letters | 2/3 | 3/3 | $0.0625 | 2,003,614 | 72.0 | 68.0 | 7.3 min | $0.0000 |
| full | odd-bills | 3/3 | 3/3 | $0.1078 | 3,980,785 | 106.0 | 100.0 | 15.9 min | $0.0000 |
| full | own-power | 3/3 | 3/3 | $0.0557 | 1,439,851 | 61.0 | 57.0 | 6.7 min | $0.0000 |
| full | redirect-count | 3/3 | 3/3 | $0.0404 | 738,105 | 39.0 | 34.0 | 3.4 min | $0.0018 |
| full | several-months | 2/3 | 3/3 | $0.2647 | 6,431,492 | 333.0 | 302.0 | 37.9 min | $0.0000 |
| full | silent-meters | 3/3 | 3/3 | $0.0347 | 740,634 | 41.0 | 38.0 | 5.1 min | $0.0000 |
| full | sun-forecast | 3/3 | 3/3 | $0.0404 | 838,192 | 45.0 | 41.0 | 5.7 min | $0.0000 |
| full | **all** | 27/33 | 33/33 | $0.9810 | 28,643,274 | 1052.0 | 971.0 | 127.8 min | $0.0018 |
| no-checks | bookkeepers-sums | 0/3 | 3/3 | $0.1340 | 4,577,894 | 107.0 | 98.0 | 14.5 min | $0.0000 |
| no-checks | energy-by-band | 3/3 | 3/3 | $0.0614 | 1,842,517 | 70.0 | 66.0 | 6.9 min | $0.0000 |
| no-checks | grid-peaks | 3/3 | 3/3 | $0.0597 | 1,424,631 | 58.0 | 53.0 | 6.9 min | $0.0000 |
| no-checks | inspection-list | 2/3 | 3/3 | $0.0439 | 916,612 | 45.0 | 41.0 | 5.3 min | $0.0000 |
| no-checks | letters | 3/3 | 3/3 | $0.0713 | 2,283,793 | 81.0 | 75.0 | 7.4 min | $0.0000 |
| no-checks | odd-bills | 3/3 | 3/3 | $0.1058 | 4,132,970 | 104.0 | 98.0 | 13.0 min | $0.0000 |
| no-checks | own-power | 3/3 | 3/3 | $0.0556 | 1,496,313 | 62.0 | 58.0 | 6.9 min | $0.0000 |
| no-checks | redirect-count | 1/3 | 3/3 | $0.0399 | 884,318 | 51.0 | 45.0 | 3.2 min | $0.0019 |
| no-checks | several-months | 3/3 | 3/3 | $0.2463 | 5,733,889 | 303.0 | 276.0 | 28.4 min | $0.0000 |
| no-checks | silent-meters | 2/3 | 3/3 | $0.0395 | 838,272 | 45.0 | 41.0 | 4.7 min | $0.0000 |
| no-checks | sun-forecast | 3/3 | 3/3 | $0.0498 | 1,159,288 | 52.0 | 48.0 | 5.5 min | $0.0000 |
| no-checks | **all** | 26/33 | 33/33 | $0.9071 | 25,290,497 | 978.0 | 899.0 | 102.7 min | $0.0019 |
| no-reviewer | bookkeepers-sums | 0/3 | 3/3 | $0.0807 | 2,757,721 | 61.0 | 61.0 | 9.2 min | $0.0000 |
| no-reviewer | energy-by-band | 3/3 | 3/3 | $0.0514 | 1,548,903 | 59.0 | 59.0 | 5.8 min | $0.0000 |
| no-reviewer | grid-peaks | 3/3 | 3/3 | $0.0404 | 914,748 | 41.0 | 41.0 | 5.1 min | $0.0000 |
| no-reviewer | inspection-list | 2/3 | 3/3 | $0.0380 | 905,261 | 44.0 | 44.0 | 5.2 min | $0.0000 |
| no-reviewer | letters | 2/3 | 3/3 | $0.0437 | 1,183,077 | 49.0 | 49.0 | 5.4 min | $0.0000 |
| no-reviewer | odd-bills | 1/3 | 3/3 | $0.0589 | 2,071,406 | 63.0 | 63.0 | 7.4 min | $0.0000 |
| no-reviewer | own-power | 2/3 | 3/3 | $0.0392 | 951,545 | 45.0 | 45.0 | 5.3 min | $0.0000 |
| no-reviewer | redirect-count | 3/3 | 3/3 | $0.0251 | 652,476 | 43.0 | 43.0 | 1.8 min | $0.0018 |
| no-reviewer | several-months | 3/3 | 3/3 | $0.2311 | 6,107,199 | 297.0 | 297.0 | 33.0 min | $0.0000 |
| no-reviewer | silent-meters | 0/3 | 3/3 | $0.0312 | 720,282 | 38.0 | 38.0 | 5.0 min | $0.0000 |
| no-reviewer | sun-forecast | 2/3 | 3/3 | $0.0368 | 858,485 | 41.0 | 41.0 | 5.1 min | $0.0000 |
| no-reviewer | **all** | 21/33 | 33/33 | $0.6765 | 18,671,103 | 781.0 | 781.0 | 88.3 min | $0.0018 |
| no-reset | bookkeepers-sums | 1/3 | 3/3 | $0.1241 | 4,093,828 | 85.0 | 79.0 | 16.0 min | $0.0000 |
| no-reset | energy-by-band | 2/3 | 3/3 | $0.0739 | 2,393,993 | 83.0 | 78.0 | 9.2 min | $0.0000 |
| no-reset | grid-peaks | 2/3 | 3/3 | $0.0441 | 922,278 | 47.0 | 43.0 | 6.0 min | $0.0000 |
| no-reset | inspection-list | 3/3 | 3/3 | $0.0547 | 1,403,490 | 65.0 | 59.0 | 7.4 min | $0.0000 |
| no-reset | letters | 2/3 | 3/3 | $0.0649 | 1,967,989 | 71.0 | 66.0 | 8.3 min | $0.0000 |
| no-reset | odd-bills | 2/3 | 3/3 | $0.0849 | 2,997,606 | 82.0 | 76.0 | 12.2 min | $0.0000 |
| no-reset | own-power | 3/3 | 3/3 | $0.0548 | 1,456,628 | 64.0 | 60.0 | 7.2 min | $0.0000 |
| no-reset | redirect-count | 3/3 | 3/3 | $0.0393 | 614,852 | 36.0 | 30.0 | 3.4 min | $0.0018 |
| no-reset | several-months | 1/3 | 3/3 | $0.2586 | 6,385,618 | 319.0 | 292.0 | 37.8 min | $0.0000 |
| no-reset | silent-meters | 3/3 | 3/3 | $0.0383 | 801,155 | 43.0 | 39.0 | 5.8 min | $0.0000 |
| no-reset | sun-forecast | 3/3 | 3/3 | $0.0418 | 799,967 | 41.0 | 37.0 | 5.4 min | $0.0000 |
| no-reset | **all** | 25/33 | 33/33 | $0.8793 | 23,837,404 | 936.0 | 859.0 | 118.7 min | $0.0018 |

</details>

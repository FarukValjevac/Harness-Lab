# Study · haiku · 2026-12-26

6 configurations × 11 tasks × 3, for each worker model.

- Command: `harness study --models haiku --split held-out --repeat 3 --limit-usd 3.5 --workers 4`
- Machine: Linux x86_64, 4 CPUs
- Not complete: paused after 125 runs: the limit of $3.5 has no room for more runs ($3.07 spent). A dash stands for what did not run in full.

## What each part adds

Points of the pass rate that the full harness has more than the harness without the part. ± is the noise of the difference (one standard deviation, from the repeated runs); a smaller difference may be chance.

| Without | haiku |
|---|---|
| Guides, CheckGate, CitationGuard, Reviewer, ContextReset (`bare`) | +15 ± 9 |
| Guides (`no-guides`) | -3 ± 9 |
| CheckGate, CitationGuard (`no-checks`) | – |
| Reviewer (`no-reviewer`) | – |
| ContextReset (`no-reset`) | – |

## Passed, and dollars per passed task

| Harness | haiku |
|---|---|
| bare | 67% · $0.0340 |
| full | 82% · $0.0336 |
| no-guides | 85% · $0.0324 |
| no-checks | – · – |
| no-reviewer | – · – |
| no-reset | – · – |


## haiku · claude-haiku-5-5 via anthropic · 2026-12-26 · split held-out · 4 runs at once

Harness version: 9de4215 + uncommitted changes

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
| bare | **22/33** (67% ± 12%) | 22/30 | 0/3 | 100% ± 0% | $0.0227 ± $0.0007 | 650,215 ± 30,847 | 25.7 ± 0.8 | 25.7 ± 0.8 | 2.7 min ± 0.1 min | 3.00 ± 0.00 | $0.0001 ± $0.0000 | 0 | 1 |
| full | **27/33** (82% ± 10%) | 24/30 | 3/3 | 100% ± 0% | $0.0275 ± $0.0023 | 745,926 ± 82,806 | 29.3 ± 2.3 | 26.9 ± 2.1 | 3.8 min ± 0.3 min | 2.33 ± 1.15 | $0.0001 ± $0.0000 | 10 | 1 |
| no-guides | **28/33** (85% ± 10%) | 25/30 | 3/3 | 100% ± 0% | $0.0275 ± $0.0019 | 746,898 ± 77,359 | 29.5 ± 2.2 | 27.2 ± 2.1 | 3.7 min ± 0.2 min | 3.00 ± 0.00 | $0.0001 ± $0.0000 | 8 | 1 |
| no-checks | **20/26** (78% ± 9%) | 20/23 | 0/3 | 100% ± 0% | $0.0296 ± $0.0021 | 821,526 ± 87,137 | 31.9 ± 1.9 | 29.2 ± 1.8 | 3.5 min ± 0.2 min | 2.67 ± 0.58 | $0.0001 ± $0.0000 | 8 | 1 |

± is the noise: how far the average over one run of each task moves by chance (one standard deviation, from the repeated runs).
The judge graded the answers to tasks with a reference answer: A = 3, B = 2, C = 1, F = 0.

<details><summary>Per task</summary>

| Task | bare | full | no-guides | no-checks |
|---|---|---|---|---|
| bookkeepers-sums | ✓✓✗ | ✓✓✗ | ✓✗✗ | ✓✗✗ |
| energy-by-band | ✓✓✓ | ✓✓✓ | ✓✓✓ | ✓✓✓ |
| grid-peaks | ✓✓✓ | ✓✓✗ | ✓✓✓ | ✓✓✓ |
| inspection-list | ✓✓✓ | ✓✓✓ | ✓✓✓ | ✓✓✓ |
| letters | ✓✓✓ | ✗✓✗ | ✓✗✓ | ✓✓✗ |
| odd-bills | ✓✗✗ | ✓✓✓ | ✓✓✓ | ✓✓✓ |
| own-power | ✓✓✓ | ✓✓✓ | ✓✓✗ | ✓✓✓ |
| redirect-count | ✗✗✗ AAA | ✓✓✓ AAC | ✓✓✓ AAA | ✗✗✗ ABA |
| several-months | ✗✗✓ | ✓✗✗ | ✓✓✓ | ✓✓ |
| silent-meters | ✗✓✗ | ✓✓✓ | ✓✓✓ |  |
| sun-forecast | ✓✗✓ | ✓✓✓ | ✗✓✓ |  |

Totals of all runs:

| Harness | Task | Passed | Without a person | Cost | Tokens | Model calls | Steps | Time | Judge cost |
|---|---|---|---|---|---|---|---|---|---|
| bare | bookkeepers-sums | 2/3 | 3/3 | $0.0886 | 3,068,737 | 67.0 | 67.0 | 9.5 min | $0.0000 |
| bare | energy-by-band | 3/3 | 3/3 | $0.0647 | 2,072,859 | 70.0 | 70.0 | 6.6 min | $0.0000 |
| bare | grid-peaks | 3/3 | 3/3 | $0.0442 | 1,121,841 | 47.0 | 47.0 | 5.5 min | $0.0000 |
| bare | inspection-list | 3/3 | 3/3 | $0.0414 | 1,035,009 | 48.0 | 48.0 | 5.1 min | $0.0000 |
| bare | letters | 3/3 | 3/3 | $0.0597 | 2,108,383 | 76.0 | 76.0 | 6.9 min | $0.0000 |
| bare | odd-bills | 1/3 | 3/3 | $0.0543 | 1,828,136 | 58.0 | 58.0 | 7.0 min | $0.0000 |
| bare | own-power | 3/3 | 3/3 | $0.0460 | 1,263,569 | 54.0 | 54.0 | 5.9 min | $0.0000 |
| bare | redirect-count | 0/3 | 3/3 | $0.0230 | 560,920 | 37.0 | 37.0 | 1.6 min | $0.0017 |
| bare | several-months | 1/3 | 3/3 | $0.2477 | 6,461,712 | 298.0 | 298.0 | 32.0 min | $0.0000 |
| bare | silent-meters | 1/3 | 3/3 | $0.0383 | 1,026,536 | 50.0 | 50.0 | 5.3 min | $0.0000 |
| bare | sun-forecast | 2/3 | 3/3 | $0.0399 | 909,380 | 43.0 | 43.0 | 4.8 min | $0.0000 |
| bare | **all** | 22/33 | 33/33 | $0.7478 | 21,457,082 | 848.0 | 848.0 | 90.3 min | $0.0017 |
| full | bookkeepers-sums | 2/3 | 3/3 | $0.1476 | 4,843,598 | 108.0 | 99.0 | 19.4 min | $0.0000 |
| full | energy-by-band | 3/3 | 3/3 | $0.0576 | 1,644,961 | 66.0 | 62.0 | 7.0 min | $0.0000 |
| full | grid-peaks | 2/3 | 3/3 | $0.0661 | 1,804,704 | 65.0 | 60.0 | 9.1 min | $0.0000 |
| full | inspection-list | 3/3 | 3/3 | $0.0401 | 866,636 | 46.0 | 42.0 | 6.0 min | $0.0000 |
| full | letters | 1/3 | 3/3 | $0.0497 | 1,360,827 | 57.0 | 53.0 | 6.7 min | $0.0000 |
| full | odd-bills | 3/3 | 3/3 | $0.0864 | 2,847,370 | 81.0 | 75.0 | 13.5 min | $0.0000 |
| full | own-power | 3/3 | 3/3 | $0.0583 | 1,512,388 | 60.0 | 56.0 | 7.4 min | $0.0000 |
| full | redirect-count | 3/3 | 3/3 | $0.0446 | 938,566 | 47.0 | 41.0 | 3.5 min | $0.0017 |
| full | several-months | 1/3 | 3/3 | $0.2768 | 7,089,866 | 349.0 | 318.0 | 42.8 min | $0.0000 |
| full | silent-meters | 3/3 | 3/3 | $0.0417 | 973,779 | 49.0 | 45.0 | 5.9 min | $0.0000 |
| full | sun-forecast | 3/3 | 3/3 | $0.0371 | 732,877 | 40.0 | 37.0 | 5.2 min | $0.0000 |
| full | **all** | 27/33 | 33/33 | $0.9059 | 24,615,572 | 968.0 | 888.0 | 126.6 min | $0.0017 |
| no-guides | bookkeepers-sums | 1/3 | 3/3 | $0.1436 | 4,819,495 | 111.0 | 103.0 | 18.5 min | $0.0000 |
| no-guides | energy-by-band | 3/3 | 3/3 | $0.0740 | 2,306,081 | 80.0 | 76.0 | 9.0 min | $0.0000 |
| no-guides | grid-peaks | 3/3 | 3/3 | $0.0514 | 1,186,679 | 52.0 | 48.0 | 6.8 min | $0.0000 |
| no-guides | inspection-list | 3/3 | 3/3 | $0.0411 | 818,783 | 45.0 | 41.0 | 6.2 min | $0.0000 |
| no-guides | letters | 2/3 | 3/3 | $0.0702 | 2,196,215 | 81.0 | 75.0 | 9.6 min | $0.0000 |
| no-guides | odd-bills | 3/3 | 3/3 | $0.0729 | 2,355,083 | 72.0 | 66.0 | 12.2 min | $0.0000 |
| no-guides | own-power | 2/3 | 3/3 | $0.0490 | 1,217,362 | 54.0 | 51.0 | 6.2 min | $0.0000 |
| no-guides | redirect-count | 3/3 | 3/3 | $0.0432 | 791,242 | 43.0 | 37.0 | 3.8 min | $0.0019 |
| no-guides | several-months | 3/3 | 3/3 | $0.2766 | 7,081,936 | 341.0 | 313.0 | 39.2 min | $0.0000 |
| no-guides | silent-meters | 3/3 | 3/3 | $0.0427 | 1,032,266 | 52.0 | 49.0 | 5.4 min | $0.0000 |
| no-guides | sun-forecast | 2/3 | 3/3 | $0.0419 | 842,483 | 43.0 | 40.0 | 5.5 min | $0.0000 |
| no-guides | **all** | 28/33 | 33/33 | $0.9065 | 24,647,625 | 974.0 | 899.0 | 122.4 min | $0.0019 |
| no-checks | bookkeepers-sums | 1/3 | 3/3 | $0.1341 | 4,240,387 | 102.0 | 94.0 | 15.2 min | $0.0000 |
| no-checks | energy-by-band | 3/3 | 3/3 | $0.0659 | 2,224,116 | 80.0 | 76.0 | 7.2 min | $0.0000 |
| no-checks | grid-peaks | 3/3 | 3/3 | $0.0420 | 828,781 | 42.0 | 38.0 | 4.6 min | $0.0000 |
| no-checks | inspection-list | 3/3 | 3/3 | $0.0446 | 1,091,152 | 53.0 | 48.0 | 5.5 min | $0.0000 |
| no-checks | letters | 2/3 | 3/3 | $0.0474 | 1,331,707 | 55.0 | 52.0 | 5.2 min | $0.0000 |
| no-checks | odd-bills | 3/3 | 3/3 | $0.0919 | 3,191,502 | 84.0 | 78.0 | 12.4 min | $0.0000 |
| no-checks | own-power | 3/3 | 3/3 | $0.0476 | 1,129,703 | 50.0 | 47.0 | 6.6 min | $0.0000 |
| no-checks | redirect-count | 0/3 | 3/3 | $0.0386 | 661,680 | 39.0 | 33.0 | 3.3 min | $0.0019 |
| no-checks | several-months | 2/2 | 2/2 | $0.1920 | 4,988,109 | 237.0 | 215.0 | 22.9 min | $0.0000 |
| no-checks | **all** | 20/26 | 26/26 | $0.7040 | 19,687,137 | 742.0 | 681.0 | 83.1 min | $0.0019 |

</details>

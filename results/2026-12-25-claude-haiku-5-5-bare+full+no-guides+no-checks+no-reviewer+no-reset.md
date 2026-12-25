### Results · claude-haiku-5-5 via anthropic · 2026-12-25 · split tiny · 6 runs at once

Harness version: c5cbd60 + uncommitted changes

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
| bare | **6/15** (40% ± 23%) | 6/12 | 0/3 | 100% ± 0% | $0.0105 ± $0.0011 | 263,950 ± 25,770 | 12.9 ± 0.7 | 12.9 ± 0.7 | 1.2 min ± 0.1 min | 1.33 ± 0.58 | $0.0001 ± $0.0000 | 0 | 1 |
| full | **6/15** (40% ± 16%) | 4/12 | 2/3 | 100% ± 0% | $0.0125 ± $0.0011 | 280,962 ± 35,672 | 14.9 ± 1.2 | 13.5 ± 1.1 | 1.5 min ± 0.2 min | 2.00 ± 1.00 | $0.0001 ± $0.0000 | 4 | 1 |
| no-guides | **5/15** (33% ± 23%) | 4/12 | 1/3 | 100% ± 0% | $0.0147 ± $0.0020 | 376,432 ± 77,009 | 18.1 ± 2.3 | 16.4 ± 2.1 | 1.7 min ± 0.2 min | 0.67 ± 0.58 | $0.0001 ± $0.0000 | 5 | 1 |
| no-checks | **4/15** (27% ± 20%) | 3/12 | 1/3 | 100% ± 0% | $0.0136 ± $0.0013 | 346,514 ± 52,092 | 16.6 ± 1.1 | 15.1 ± 1.0 | 1.5 min ± 0.1 min | 1.00 ± 0.00 | $0.0001 ± $0.0000 | 6 | 1 |
| no-reviewer | **4/15** (27% ± 12%) | 1/12 | 3/3 | 100% ± 0% | $0.0087 ± $0.0010 | 210,689 ± 31,979 | 11.4 ± 1.0 | 11.4 ± 1.0 | 1.1 min ± 0.1 min | 2.00 ± 0.00 | $0.0001 ± $0.0000 | 0 | 1 |
| no-reset | **4/15** (27% ± 20%) | 3/12 | 1/3 | 100% ± 0% | $0.0144 ± $0.0019 | 385,780 ± 81,865 | 18.1 ± 2.5 | 16.5 ± 2.4 | 1.7 min ± 0.2 min | 1.33 ± 0.58 | $0.0001 ± $0.0000 | 7 | 1 |

± is the noise: how far the average over one run of each task moves by chance (one standard deviation, from the repeated runs).
The judge graded the answers to tasks with a reference answer: A = 3, B = 2, C = 1, F = 0.

<details><summary>Per task</summary>

| Task | bare | full | no-guides | no-checks | no-reviewer | no-reset |
|---|---|---|---|---|---|---|
| beam-deposit | ✗✓✓ | ✗✗✗ | ✗✗✗ | ✗✗✗ | ✗✗✗ | ✗✗✗ |
| bills-csv | ✓✗✓ | ✗✓✗ | ✗✗✓ | ✓✗✗ | ✗✗✗ | ✗✗✓ |
| email-length | ✗✗✗ BCC | ✓✓✗ BAC | ✓✗✗ CFC | ✗✗✓ CCC | ✓✓✓ BBB | ✗✓✗ CBC |
| leavers-bills | ✗✗✓ | ✓✓✓ | ✗✓✓ | ✗✓✓ | ✗✗✗ | ✓✓✗ |
| meter-swaps | ✗✗✓ | ✗✗✗ | ✗✗✓ | ✗✗✗ | ✗✗✓ | ✗✗✗ |

Totals of all runs:

| Harness | Task | Passed | Without a person | Cost | Tokens | Model calls | Steps | Time | Judge cost |
|---|---|---|---|---|---|---|---|---|---|
| bare | beam-deposit | 2/3 | 3/3 | $0.0405 | 1,051,904 | 45.0 | 45.0 | 4.2 min | $0.0000 |
| bare | bills-csv | 2/3 | 3/3 | $0.0362 | 813,923 | 40.0 | 40.0 | 4.6 min | $0.0000 |
| bare | email-length | 0/3 | 3/3 | $0.0129 | 245,659 | 25.0 | 25.0 | 1.0 min | $0.0014 |
| bare | leavers-bills | 1/3 | 3/3 | $0.0309 | 815,642 | 37.0 | 37.0 | 3.4 min | $0.0000 |
| bare | meter-swaps | 1/3 | 3/3 | $0.0375 | 1,032,128 | 47.0 | 47.0 | 4.2 min | $0.0000 |
| bare | **all** | 6/15 | 15/15 | $0.1578 | 3,959,256 | 194.0 | 194.0 | 17.4 min | $0.0014 |
| full | beam-deposit | 0/3 | 3/3 | $0.0356 | 827,172 | 43.0 | 39.0 | 4.2 min | $0.0000 |
| full | bills-csv | 1/3 | 3/3 | $0.0342 | 754,914 | 43.0 | 39.0 | 4.2 min | $0.0000 |
| full | email-length | 2/3 | 3/3 | $0.0338 | 702,402 | 48.0 | 42.0 | 2.6 min | $0.0014 |
| full | leavers-bills | 3/3 | 3/3 | $0.0502 | 1,243,749 | 53.0 | 48.0 | 7.2 min | $0.0000 |
| full | meter-swaps | 0/3 | 3/3 | $0.0330 | 686,186 | 37.0 | 34.0 | 3.9 min | $0.0000 |
| full | **all** | 6/15 | 15/15 | $0.1868 | 4,214,423 | 224.0 | 202.0 | 22.2 min | $0.0014 |
| no-guides | beam-deposit | 0/3 | 3/3 | $0.0436 | 1,238,817 | 53.0 | 49.0 | 4.7 min | $0.0000 |
| no-guides | bills-csv | 1/3 | 3/3 | $0.0376 | 910,512 | 51.0 | 47.0 | 5.0 min | $0.0000 |
| no-guides | email-length | 1/3 | 3/3 | $0.0320 | 569,796 | 44.0 | 38.0 | 2.9 min | $0.0013 |
| no-guides | leavers-bills | 2/3 | 3/3 | $0.0562 | 1,536,040 | 61.0 | 55.0 | 7.9 min | $0.0000 |
| no-guides | meter-swaps | 1/3 | 3/3 | $0.0511 | 1,391,310 | 62.0 | 57.0 | 5.7 min | $0.0000 |
| no-guides | **all** | 5/15 | 15/15 | $0.2205 | 5,646,475 | 271.0 | 246.0 | 26.2 min | $0.0013 |
| no-checks | beam-deposit | 0/3 | 3/3 | $0.0371 | 1,035,881 | 50.0 | 47.0 | 3.9 min | $0.0000 |
| no-checks | bills-csv | 1/3 | 3/3 | $0.0297 | 623,659 | 38.0 | 34.0 | 3.3 min | $0.0000 |
| no-checks | email-length | 1/3 | 3/3 | $0.0290 | 521,117 | 42.0 | 36.0 | 2.3 min | $0.0014 |
| no-checks | leavers-bills | 2/3 | 3/3 | $0.0702 | 2,011,334 | 68.0 | 62.0 | 8.1 min | $0.0000 |
| no-checks | meter-swaps | 0/3 | 3/3 | $0.0384 | 1,005,717 | 51.0 | 47.0 | 4.2 min | $0.0000 |
| no-checks | **all** | 4/15 | 15/15 | $0.2043 | 5,197,708 | 249.0 | 226.0 | 21.9 min | $0.0014 |
| no-reviewer | beam-deposit | 0/3 | 3/3 | $0.0290 | 706,565 | 34.0 | 34.0 | 3.6 min | $0.0000 |
| no-reviewer | bills-csv | 0/3 | 3/3 | $0.0229 | 511,098 | 32.0 | 32.0 | 3.3 min | $0.0000 |
| no-reviewer | email-length | 3/3 | 3/3 | $0.0135 | 289,377 | 28.0 | 28.0 | 0.9 min | $0.0013 |
| no-reviewer | leavers-bills | 0/3 | 3/3 | $0.0328 | 809,197 | 36.0 | 36.0 | 4.6 min | $0.0000 |
| no-reviewer | meter-swaps | 1/3 | 3/3 | $0.0324 | 844,094 | 41.0 | 41.0 | 3.6 min | $0.0000 |
| no-reviewer | **all** | 4/15 | 15/15 | $0.1307 | 3,160,331 | 171.0 | 171.0 | 16.1 min | $0.0013 |
| no-reset | beam-deposit | 0/3 | 3/3 | $0.0336 | 818,511 | 41.0 | 38.0 | 3.7 min | $0.0000 |
| no-reset | bills-csv | 1/3 | 3/3 | $0.0320 | 781,145 | 45.0 | 41.0 | 3.9 min | $0.0000 |
| no-reset | email-length | 1/3 | 3/3 | $0.0371 | 813,502 | 52.0 | 46.0 | 2.8 min | $0.0014 |
| no-reset | leavers-bills | 2/3 | 3/3 | $0.0617 | 1,910,211 | 72.0 | 66.0 | 8.6 min | $0.0000 |
| no-reset | meter-swaps | 0/3 | 3/3 | $0.0520 | 1,463,332 | 62.0 | 57.0 | 6.3 min | $0.0000 |
| no-reset | **all** | 4/15 | 15/15 | $0.2164 | 5,786,701 | 272.0 | 248.0 | 25.3 min | $0.0014 |

</details>

# full and one part switched off, 12 tasks × 3 runs: v2's agent loop, commit c7fdbeb

Model harness-coder (qwen2.5-coder 3B, 8,192 tokens) with Ollama 0.40.26 on GitHub's free Linux runners (`ubuntu-24.04`, no GPU), with
`max_minutes = 16` instead of 8 because these machines are slow. Each task ran on two machines: one for full, no-guides and no-checks, one
for no-reviewer and no-reset. Each table below is a file that `harness eval` wrote, unedited, with its command and processor.

## `uv run harness eval --only full,no-guides,no-checks --tasks chunk --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | 0/3 | – | 9.0 | 12.1 min | 27,377 | 1 |
| no-guides | **0/3** (0%) | 0/3 | – | 20.3 | 7.8 min | 58,792 | 0 |
| no-checks | **0/3** (0%) | 0/3 | – | 14.3 | 9.3 min | 33,997 | 1 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| chunk | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks chunk --repeat 3`

Processor: INTEL(R) XEON(R) PLATINUM 8573C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | 0/3 | – | 4.3 | 3.5 min | 7,552 | 0 |
| no-reset | **0/3** (0%) | 0/3 | – | 13.7 | 17.8 min | 46,538 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| chunk | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks cli-count --repeat 3`

Processor: INTEL(R) XEON(R) PLATINUM 8573C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | 0/3 | – | 12.0 | 18.8 min | 39,713 | 0 |
| no-guides | **0/3** (0%) | 0/3 | – | 4.7 | 12.5 min | 14,006 | 0 |
| no-checks | **0/3** (0%) | 0/3 | – | 7.3 | 17.6 min | 24,697 | 0 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| cli-count | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks cli-count --repeat 3`

Processor: AMD EPYC 9V45 96-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | 0/3 | – | 1.3 | 1.7 min | 2,952 | 0 |
| no-reset | **0/3** (0%) | 0/3 | – | 21.0 | 15.0 min | 106,663 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| cli-count | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks fix-word-count --repeat 3`

Processor: INTEL(R) XEON(R) PLATINUM 8573C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **1/3** (33%) | 1/3 | – | 7.0 | 15.2 min | 22,049 | 1 |
| no-guides | **0/3** (0%) | 0/3 | – | 20.7 | 8.2 min | 54,918 | 0 |
| no-checks | **2/3** (67%) | 2/3 | – | 18.0 | 12.5 min | 57,837 | 2 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| fix-word-count | ✓✗✗ | ✗✗✗ | ✓✓✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks fix-word-count --repeat 3`

Processor: INTEL(R) XEON(R) PLATINUM 8573C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **2/3** (67%) | 2/3 | – | 5.7 | 1.0 min | 7,491 | 0 |
| no-reset | **0/3** (0%) | 0/3 | – | 17.3 | 17.1 min | 69,845 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| fix-word-count | ✓✓✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks parse-duration --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | 0/3 | – | 25.0 | 7.8 min | 72,184 | 0 |
| no-guides | **0/3** (0%) | 0/3 | – | 25.0 | 13.0 min | 81,141 | 0 |
| no-checks | **0/3** (0%) | 0/3 | – | 15.0 | 14.8 min | 46,217 | 2 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| parse-duration | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks parse-duration --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | 0/3 | – | 8.0 | 7.7 min | 19,706 | 0 |
| no-reset | **0/3** (0%) | 0/3 | – | 18.0 | 12.0 min | 57,753 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| parse-duration | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks research-cap --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | – | 0/3 | 32.0 | 13.1 min | 109,771 | 0 |
| no-guides | **0/3** (0%) | – | 0/3 | 38.7 | 15.9 min | 128,591 | 0 |
| no-checks | **2/3** (67%) | – | 2/3 | 1.0 | 0.3 min | 567 | 0 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| research-cap | ✗✗✗ | ✗✗✗ | ✓✓✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks research-cap --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | – | 0/3 | 22.7 | 10.9 min | 75,612 | 0 |
| no-reset | **0/3** (0%) | – | 0/3 | 25.0 | 6.9 min | 76,738 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| research-cap | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks research-engine --repeat 3`

Processor: AMD EPYC 7763 64-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | – | 0/3 | 33.0 | 11.1 min | 107,116 | 0 |
| no-guides | **0/3** (0%) | – | 0/3 | 37.0 | 29.8 min | 134,258 | 0 |
| no-checks | **0/3** (0%) | – | 0/3 | 1.0 | 0.4 min | 589 | 0 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| research-engine | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks research-engine --repeat 3`

Processor: AMD EPYC 7763 64-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | – | 0/3 | 38.3 | 17.8 min | 123,407 | 0 |
| no-reset | **0/3** (0%) | – | 0/3 | 25.0 | 9.8 min | 94,399 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| research-engine | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks research-python --repeat 3`

Processor: INTEL(R) XEON(R) PLATINUM 8573C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | – | 0/3 | 25.0 | 6.1 min | 64,980 | 0 |
| no-guides | **0/3** (0%) | – | 0/3 | 49.3 | 22.5 min | 166,763 | 0 |
| no-checks | **0/3** (0%) | – | 0/3 | 1.0 | 0.3 min | 551 | 0 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| research-python | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks research-python --repeat 3`

Processor: AMD EPYC 7763 64-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | – | 0/3 | 25.0 | 5.5 min | 62,588 | 0 |
| no-reset | **0/3** (0%) | – | 0/3 | 25.0 | 4.8 min | 63,232 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| research-python | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks research-rag --repeat 3`

Processor: AMD EPYC 9V45 96-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | – | 0/3 | 40.3 | 16.0 min | 146,826 | 0 |
| no-guides | **0/3** (0%) | – | 0/3 | 40.0 | 14.1 min | 141,736 | 0 |
| no-checks | **0/3** (0%) | – | 0/3 | 1.0 | 0.3 min | 705 | 0 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| research-rag | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks research-rag --repeat 3`

Processor: AMD EPYC 9V45 96-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | – | 0/3 | 39.7 | 13.9 min | 143,471 | 0 |
| no-reset | **0/3** (0%) | – | 0/3 | 25.0 | 5.8 min | 96,205 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| research-rag | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks roman --repeat 3`

Processor: AMD EPYC 7763 64-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | 0/3 | – | 15.0 | 17.3 min | 50,600 | 0 |
| no-guides | **0/3** (0%) | 0/3 | – | 29.3 | 12.8 min | 89,873 | 0 |
| no-checks | **0/3** (0%) | 0/3 | – | 14.0 | 13.3 min | 39,454 | 0 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| roman | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks roman --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | 0/3 | – | 13.3 | 9.0 min | 30,330 | 0 |
| no-reset | **0/3** (0%) | 0/3 | – | 17.0 | 13.0 min | 52,268 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| roman | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks slugify --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | 0/3 | – | 14.7 | 21.6 min | 53,902 | 0 |
| no-guides | **0/3** (0%) | 0/3 | – | 19.7 | 8.7 min | 55,257 | 0 |
| no-checks | **0/3** (0%) | 0/3 | – | 15.7 | 13.6 min | 48,250 | 0 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| slugify | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks slugify --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | 0/3 | – | 2.0 | 3.2 min | 3,781 | 0 |
| no-reset | **0/3** (0%) | 0/3 | – | 17.0 | 12.3 min | 54,673 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| slugify | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks title-small-words --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | 0/3 | – | 14.0 | 21.6 min | 49,139 | 0 |
| no-guides | **0/3** (0%) | 0/3 | – | 26.7 | 14.1 min | 84,803 | 0 |
| no-checks | **0/3** (0%) | 0/3 | – | 16.0 | 14.5 min | 59,458 | 2 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| title-small-words | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks title-small-words --repeat 3`

Processor: AMD EPYC 7763 64-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | 0/3 | – | 13.3 | 12.3 min | 42,062 | 0 |
| no-reset | **0/3** (0%) | 0/3 | – | 8.7 | 17.8 min | 34,052 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| title-small-words | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only full,no-guides,no-checks --tasks truncate --repeat 3`

Processor: INTEL(R) XEON(R) PLATINUM 8573C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| full | **0/3** (0%) | 0/3 | – | 19.3 | 9.1 min | 55,317 | 0 |
| no-guides | **0/3** (0%) | 0/3 | – | 31.0 | 19.8 min | 105,598 | 0 |
| no-checks | **0/3** (0%) | 0/3 | – | 15.7 | 8.3 min | 36,945 | 1 |

<details><summary>Per task</summary>

| Task | full | no-guides | no-checks |
|---|---|---|---|
| truncate | ✗✗✗ | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only no-reviewer,no-reset --tasks truncate --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| no-reviewer | **0/3** (0%) | 0/3 | – | 3.0 | 2.6 min | 5,235 | 0 |
| no-reset | **0/3** (0%) | 0/3 | – | 15.7 | 12.8 min | 36,919 | 0 |

<details><summary>Per task</summary>

| Task | no-reviewer | no-reset |
|---|---|---|
| truncate | ✗✗✗ | ✗✗✗ |

</details>

# bare and full, 12 tasks × 3 runs: v2's agent loop, commit e729915

Model harness-coder (qwen2.5-coder 3B, 8,192 tokens) with Ollama 0.40.26 on GitHub's free Linux runners (`ubuntu-24.04`, no GPU). Six
machines shared the tasks. Each table below is a file that `harness eval` wrote, unedited, with its command and processor.

## `uv run harness eval --only bare,full --tasks chunk,cli-count --repeat 3`

Processor: AMD EPYC 9V45 96-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | 0/6 | – | 3.2 | 1.2 min | 4,521 | 0 |
| full | **0/6** (0%) | 0/6 | – | 20.7 | 6.8 min | 68,246 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| chunk | ✗✗✗ | ✗✗✗ |
| cli-count | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only bare,full --tasks fix-word-count,parse-duration --repeat 3`

Processor: AMD EPYC 9V45 96-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | 0/6 | – | 5.5 | 1.0 min | 7,288 | 0 |
| full | **2/6** (33%) | 2/6 | – | 23.5 | 7.8 min | 71,447 | 2 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| fix-word-count | ✗✗✗ | ✓✓✗ |
| parse-duration | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only bare,full --tasks research-cap,research-engine --repeat 3`

Processor: Intel(R) Xeon(R) 6973P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | – | 0/6 | 1.0 | 0.4 min | 593 | 0 |
| full | **0/6** (0%) | – | 0/6 | 21.0 | 7.5 min | 63,228 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| research-cap | ✗✗✗ | ✗✗✗ |
| research-engine | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only bare,full --tasks research-python,research-rag --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | – | 0/6 | 1.2 | 0.7 min | 1,004 | 0 |
| full | **0/6** (0%) | – | 0/6 | 22.8 | 5.4 min | 61,207 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| research-python | ✗✗✗ | ✗✗✗ |
| research-rag | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only bare,full --tasks roman,slugify --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | 0/6 | – | 2.7 | 2.7 min | 4,454 | 0 |
| full | **0/6** (0%) | 0/6 | – | 6.7 | 9.2 min | 18,805 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| roman | ✗✗✗ | ✗✗✗ |
| slugify | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only bare,full --tasks title-small-words,truncate --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | 0/6 | – | 7.3 | 2.5 min | 13,311 | 0 |
| full | **0/6** (0%) | 0/6 | – | 10.8 | 10.4 min | 30,452 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| title-small-words | ✗✗✗ | ✗✗✗ |
| truncate | ✗✗✗ | ✗✗✗ |

</details>

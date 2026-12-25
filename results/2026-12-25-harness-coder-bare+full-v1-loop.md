# bare and full, 12 tasks × 3 runs: v1's agent loop, commit e1895df

Model harness-coder (qwen2.5-coder 3B, 8,192 tokens) with Ollama 0.40.26 on GitHub's free Linux runners (`ubuntu-24.04`, no GPU). Six
machines shared the tasks. Each table below is a file that `harness eval` wrote, unedited, with its command and processor.

## `uv run harness eval --only bare,full --tasks chunk,cli-count --repeat 3`

Processor: INTEL(R) XEON(R) PLATINUM 8573C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | 0/6 | – | 3.7 | 3.2 min | 5,738 | 0 |
| full | **0/6** (0%) | 0/6 | – | 9.8 | 8.6 min | 21,700 | 0 |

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
| bare | **0/6** (0%) | 0/6 | – | 3.3 | 1.0 min | 5,038 | 0 |
| full | **0/6** (0%) | 0/6 | – | 17.0 | 5.6 min | 45,479 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| fix-word-count | ✗✗✗ | ✗✗✗ |
| parse-duration | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only bare,full --tasks research-cap,research-engine --repeat 3`

Processor: Intel(R) Xeon(R) 6975P-C

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | – | 0/6 | 1.0 | 0.7 min | 745 | 0 |
| full | **0/6** (0%) | – | 0/6 | 21.3 | 8.3 min | 68,178 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| research-cap | ✗✗✗ | ✗✗✗ |
| research-engine | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only bare,full --tasks research-python,research-rag --repeat 3`

Processor: AMD EPYC 9V74 80-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | – | 0/6 | 1.3 | 0.3 min | 966 | 0 |
| full | **0/6** (0%) | – | 0/6 | 34.5 | 11.5 min | 113,600 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| research-python | ✗✗✗ | ✗✗✗ |
| research-rag | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only bare,full --tasks roman,slugify --repeat 3`

Processor: AMD EPYC 9V74 80-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | 0/6 | – | 8.7 | 1.7 min | 14,750 | 0 |
| full | **0/6** (0%) | 0/6 | – | 10.0 | 7.6 min | 25,964 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| roman | ✗✗✗ | ✗✗✗ |
| slugify | ✗✗✗ | ✗✗✗ |

</details>

## `uv run harness eval --only bare,full --tasks title-small-words,truncate --repeat 3`

Processor: AMD EPYC 9V45 96-Core Processor

### Results · harness-coder via ollama · 2026-12-25

| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs |
|---|---|---|---|---|---|---|---|
| bare | **0/6** (0%) | 0/6 | – | 3.7 | 1.1 min | 5,371 | 0 |
| full | **0/6** (0%) | 0/6 | – | 19.7 | 12.0 min | 71,848 | 0 |

<details><summary>Per task</summary>

| Task | bare | full |
|---|---|---|
| title-small-words | ✗✗✗ | ✗✗✗ |
| truncate | ✗✗✗ | ✗✗✗ |

</details>

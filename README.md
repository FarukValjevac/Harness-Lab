# harness-lab

[![CI](https://github.com/FarukValjevac/Harness-Lab/actions/workflows/ci.yml/badge.svg)](https://github.com/FarukValjevac/Harness-Lab/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/FarukValjevac/Harness-Lab)](https://github.com/FarukValjevac/Harness-Lab/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

A small, readable agent harness that makes a free local model do real work, and measures how much each part of the harness helps.

**The result so far:** the same free 3B model passes **0 of 4** tasks on its own and **4 of 4** inside the harness ([results](#results)).

> **Agent = model + harness.** The model writes the code. The harness decides what the model sees, what it may do, how its work is checked, and what happens when it goes wrong. This repository is about the harness.

Everything runs on your own machine with free tools: a 3B coding model in [Ollama](https://ollama.com), a Docker sandbox, plain Python. No API keys needed (free hosted APIs are optional, see [Models](#models)), no agent framework, about 2,800 lines you can read in an afternoon.

## Why

harness-lab is a **proof of concept**. I wanted to see harness engineering work, not just read about it: can its ideas be built small, run for free on an ordinary laptop, and be checked by anyone?

**Why a 3B model.** On purpose. A strong model hides the problems a harness exists to solve. A 3B model guesses file contents, repeats the same failing edit and calls the job done when it isn't, so every part of the harness has visible work to do, and every fix shows up in the traces.

**Why it matters for top-tier models.** The harness doesn't depend on the model's size. It depends on clear rules, checks the agent can't skip, and someone reading the traces. Stronger models fail less often, but they take on far bigger jobs, where a mistake costs more and is just as invisible in the model's own answer. Done right, the same approach around a top-tier model is where the real leverage is.

The [evals](#results) compare the bare model with the full harness, and with the full harness minus one part at a time, on the same tasks.

## What's next: v2

v1 showed that a harness makes a weak model do real work. v2 asks the next two questions: does the harness still matter when the model is strong, and which parts? And can the harness improve itself, safely? **v2 is in progress; none of it is in the code yet.** The plan:

- **Any model, one per role.** Claude, OpenRouter or a free local model, chosen for the worker, the reviewer, the judge, the screener and the improver. Built on LangChain and LangGraph.
- **Parts you can reuse.** Guides, checks, reviewer, citations, loop breaker, context reset, budget and screener as LangChain middleware you can drop into your own agent.
- **Long jobs that hold up.** A fresh worker per feature, failures handled in layers, and jobs that resume where they stopped.
- **Tasks no model has seen.** About 30 hard tasks on Lumen Collective, an invented solar cooperative with its own rulebook, next to v1's tasks kept as they are. Results with cost, time and noise, from a 3B model up to Opus.
- **Self-improvement behind a fence.** An improver proposes better configurations, better recipes for improving, and changes to the harness's own code. A person approves every proposal, a fixed rule keeps or rolls it back on held-out scores, and the improver can never change how it is judged.

Read the [spec](docs/V2_SPEC.md) and the [plan](docs/PLAN_V2.md), or pick up an issue from the [user stories](https://github.com/FarukValjevac/Harness-Lab/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22User%20Story%22). v1 stays available as the [`v1.0.0` release](https://github.com/FarukValjevac/Harness-Lab/releases/tag/v1.0.0).

## How it works

```mermaid
flowchart LR
    T[Task spec] --> S[Session]
    G["Guides<br/>AGENTS.md map · docs on request"] --> S
    S <--> L["Agent loop<br/>model ↔ tools"]
    L <--> Tools["Tools<br/>files · search · sandboxed commands · web"]
    L -- "I'm done" --> C{"Checks<br/>ruff · mypy · pytest · imports · citations"}
    C -- fail: report --> L
    C -- pass --> R{"Reviewer<br/>rubric, no tools"}
    R -- reject: reasons --> L
    R -- approve --> J["Job<br/>mark passed · commit · progress note"]
    L -- context full --> H[Handoff note] --> S
    L -. every event .-> Tr[Trace] --> E[Evals · lessons]
```

| Part | What it does | Code |
|---|---|---|
| **Agent loop** | Model ↔ tools until a final answer or a limit. Stops loops of the same failing call. | [`agent.py`](src/harness/agent.py) |
| **Tools** | File and search tools locked to the workspace; commands only from an allowlist, in a Docker container without network; Wikipedia search and page fetching that refuses local addresses. | [`tools/`](src/harness/tools) |
| **Guides** | A short `AGENTS.md` map in the prompt, longer docs only on request, validated task specs. | [`guides.py`](src/harness/guides.py) |
| **Checks** | ruff, mypy, pytest and architecture rules run when the agent says it is done; failures go back as a short report. Fast checks also run after every edit. | [`checks.py`](src/harness/checks.py) |
| **Citations** | Research answers must cite fetched sources, and quotes must really be on the page. | [`citations.py`](src/harness/citations.py) |
| **Reviewer** | A second agent with a fixed rubric sees only the task and the diff and can send the work back. | [`reviewer.py`](src/harness/reviewer.py) |
| **Memory** | A feature list only the harness can mark as passed, progress notes, one commit per feature, resumable jobs. | [`job.py`](src/harness/job.py) |
| **Context reset** | Before the context window overflows, the agent writes a handoff note and a fresh session continues. | [`agent.py`](src/harness/agent.py), [`session.py`](src/harness/session.py) |
| **Traces** | Every event as JSON lines, secrets removed, viewable as one HTML page. | [`trace.py`](src/harness/trace.py) |
| **Evals** | A practice project with 8 coding and 4 research tasks, hidden graders, and a runner that compares harness configurations. | [`evals.py`](src/harness/evals.py), [`grading.py`](src/harness/grading.py), [`practice/`](practice) |
| **Lessons** | Classifies failures across traces and proposes `AGENTS.md` rules for repeated ones; a human accepts them. | [`lessons.py`](src/harness/lessons.py) |

Every part can be switched off in [`harness.toml`](harness.toml). That is how the evals measure what each one adds.

## Quickstart

On a Mac with [Homebrew](https://brew.sh) and [Docker Desktop](https://www.docker.com/products/docker-desktop/) running:

```sh
brew install uv ollama
brew services start ollama
ollama pull qwen2.5-coder:3b          # about 2 GB

git clone https://github.com/FarukValjevac/Harness-Lab.git
cd harness-lab
ollama create harness-coder -f Modelfile   # adds the 8192-token context window, see Modelfile
uv sync
uv run harness ping                   # checks the model answers
```

Run the agent on a copy of the practice project:

```sh
cp -r practice/workspace /tmp/textkit
uv run harness run /tmp/textkit --task practice/tasks/slugify.toml
uv run harness trace runs/<the new run>   # open the printed HTML file in a browser
```

The first command in the sandbox builds a small Docker image with pytest, ruff and mypy; after that, commands start in about a second.

## Commands

| Command | What it does |
|---|---|
| `harness ping` | Checks that the configured model answers and can call tools (the agent works only through tools). |
| `harness run WORKSPACE --task T.toml [--task …]` | Starts a job and works through the tasks feature by feature. |
| `harness run WORKSPACE --resume` | Continues an interrupted job. |
| `harness eval [--only bare,full] [--tasks …] [--repeat N]` | Runs the task suite for the configurations in [`evals.toml`](evals.toml) and writes a results table to `results/`. |
| `harness trace RUN_DIR` | Prints a one-line summary of a trace and turns it into one HTML page. |
| `harness lessons [RUNS_DIR] [--workspace W]` | Writes `failures.md` and proposes rules for repeated failures. |

## Models

Any server that speaks the OpenAI chat-completions API works. Local Ollama is the default; free hosted APIs are optional and let you try bigger models without a bigger machine. Change [`harness.toml`](harness.toml) or set environment variables:

```sh
HARNESS_MODEL=qwen2.5-coder:7b uv run harness ping                                    # a bigger local model
HARNESS_PROVIDER=github HARNESS_MODEL=openai/gpt-4.1-mini GITHUB_TOKEN=$(gh auth token) uv run harness ping
HARNESS_PROVIDER=groq HARNESS_MODEL=<model id> GROQ_API_KEY=... uv run harness ping
```

| Provider | `provider` | API key variable | Free tier |
|---|---|---|---|
| [Ollama](https://ollama.com) (local) | `ollama` | none | Unlimited, on your machine |
| [GitHub Models](https://github.com/marketplace/models) | `github` | `GITHUB_TOKEN` | Every GitHub account |
| [Groq](https://console.groq.com) | `groq` | `GROQ_API_KEY` | No card needed |
| [OpenRouter](https://openrouter.ai) | `openrouter` | `OPENROUTER_API_KEY` | Model ids ending in `:free` |
| [Google Gemini](https://aistudio.google.com) | `gemini` | `GEMINI_API_KEY` | No card needed |
| Anything else (LM Studio, vLLM, ...) | `openai-compatible` | `api_key_env` | Set `base_url` |

Pick the model id from the provider's model list, and choose one that supports tool calling: the agent works only through tools. Free tiers come with per-minute and daily request limits that change often; the provider's console shows the current ones. Hosted models have far bigger context windows than a local 3B model, so raise `context_tokens` in `harness.toml` to match, or the harness hands off to a fresh session after a few thousand tokens.

**Context window:** Ollama loads models with 4,096 tokens by default and silently drops the start of longer prompts, including the instructions. The harness hands off to a fresh session at 75% of `context_tokens`. To give the model more room, raise both:

```sh
launchctl setenv OLLAMA_CONTEXT_LENGTH 8192 && brew services restart ollama
# and in harness.toml: context_tokens = 8192
```

**Rate limits:** free hosted tiers allow a few requests per minute and a daily cap, and an eval makes hundreds of requests. Two settings in `[model]` keep a run alive:

```toml
requests_per_minute = 20   # space requests out to stay under the per-minute limit (default: no spacing)
max_wait_s = 120           # longest wait for a limit to reset (default: 120)
```

When the provider answers 429, the harness waits as long as its `Retry-After` header asks, or backs off from 5 seconds up to 80, retrying up to five times. If the provider asks to wait longer than `max_wait_s`, usually because the daily cap is used up, the job pauses instead of failing the feature: no attempt is counted, and `harness run WORKSPACE --resume` continues later. `harness eval` stops and writes the results of the runs it finished.

## Results

Results are written by `harness eval` to [`results/`](results). Each table names the model and provider and shows the average tokens per run, and every trace starts with the provider, model and endpoint that produced it, so results from hosted models stay comparable when a model name later points elsewhere. The latest run ([`results/2026-11-29-harness-coder.md`](results/2026-11-29-harness-coder.md)), qwen2.5-coder 3B with an 8,192-token context window, one run per task:

| Harness | Passed | Code | Research | Avg steps | Avg time |
|---|---|---|---|---|---|
| bare | **0/4** (0%) | 0/3 | 0/1 | 5.2 | 1.4 min |
| full | **4/4** (100%) | 3/3 | 1/1 | 18.0 | 7.9 min |

| Task | bare | full |
|---|---|---|
| fix-word-count | ✗ | ✓ |
| research-python | ✗ | ✓ |
| slugify | ✗ | ✓ |
| title-small-words | ✗ | ✓ |

**What it shows.** The same 3B model fails every task on its own and passes every task inside the harness. The bare model stops early: it averages about five steps and declares the work done before the change is made or tested. Without checks nothing stops it, so the first plain-text reply ends the run. With the full harness it can't finish until ruff, mypy, pytest and the reviewer agree (or, for research, the citation check passes). It takes more steps to get there, and the hidden graders confirm the work.

### Ablations: one part switched off

Each configuration is the full harness with one part removed ([`results/ablations/2026-11-30-harness-coder.md`](results/ablations/2026-11-30-harness-coder.md)). Same model, same 4 tasks, one run per task:

| Harness | Passed | Code | Research | Avg steps | Avg time |
|---|---|---|---|---|---|
| no-guides | **0/4** (0%) | 0/3 | 0/1 | 24.5 | 6.5 min |
| no-checks | **2/4** (50%) | 1/3 | 1/1 | 12.5 | 6.4 min |
| no-reviewer | **1/4** (25%) | 1/3 | 0/1 | 8.8 | 4.1 min |
| no-reset | **1/4** (25%) | 1/3 | 0/1 | 12.0 | 5.5 min |

| Task | no-guides | no-checks | no-reviewer | no-reset |
|---|---|---|---|---|
| fix-word-count | ✗ | ✓ | ✓ | ✓ |
| research-python | ✗ | ✓ | ✗ | ✗ |
| slugify | ✗ | ✗ | ✗ | ✗ |
| title-small-words | ✗ | ✗ | ✗ | ✗ |

**What the ablations show.**

- *Guides matter most.* Without `AGENTS.md` and the acceptance criteria, nothing passes. The model takes the most steps of any configuration (24.5 on average) and still fails fix-word-count, which every other configuration solves.
- *The harder code tasks fail as soon as any part is off.* slugify (an error in the hidden tests) and title-small-words (one hidden test failing) did not pass in any ablation.
- *The no-checks research pass is a weak one.* The model answered in a single step from memory, without fetching any page. The grader accepted it because the cited Wikipedia page holds the facts. With checks on, the citation check would have rejected a source the agent never read.
- *Reviewer and context reset can't be ranked yet.* Both pass only fix-word-count, and with one run per task a difference of one task is within noise.

**What it doesn't show yet.**

- *How much each part adds, reliably.* Each ablation ran once on 4 tasks. Ranking the parts needs `--repeat` and more tasks.
- *How it does on new tasks.* These 4 tasks are the ones the first eval run exposed problems on, and the harness was fixed against them ([#43](https://github.com/FarukValjevac/Harness-Lab/issues/43)). The other 8 tasks in the suite were not run.
- *How stable it is.* Each task ran once, and the full harness averaged 7.9 minutes against an 8-minute limit per session, so some passes were close to timing out. Expect some variance with `--repeat`.
- *A fair research comparison.* Without guides the model is never told the `Sources:` answer format that the grader requires, so bare research fails on format, whatever the model knows.
- *Whether the harness matters more than the model.* Only one model was tested. That claim needs a bigger model running bare as a baseline.
- *How often the reviewer approved.* After two rejections the reviewer lets the work through. The hidden graders still decide pass or fail, but the run doesn't record how often that happened.

To reproduce: `uv run harness eval --only bare,full --tasks fix-word-count,research-python,slugify,title-small-words`, and for the ablations `--only no-guides,no-checks,no-reviewer,no-reset` with the same tasks.

## Safety

- Commands run in a throwaway Docker container with `--network none`, memory, CPU and process limits, and a timeout. Only allowlisted programs run; there is no shell.
- File tools cannot leave the workspace (`..`, absolute paths and symlinks are refused) and cannot touch `.git` or `.harness`.
- Web tools only fetch public http(s) addresses, and check every redirect again, so the agent cannot reach your machine or local network.
- Every workspace gets its own git repository; the harness never commits to or resets a repository it does not own.
- Traces never contain tokens or keys.
- With a hosted provider, everything the agent sends leaves your machine: the task, the files it reads and command output. Some free tiers may use that data to train their models. Use hosted providers only for code you are allowed to share, and check the provider's terms.

`sandbox.kind = "local"` runs commands directly on your machine without isolation. Only use it with models you trust.

## Development

```sh
uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest
```

Tests use a scripted fake model and never call a real model or the network. The one Docker test is skipped when Docker is not running.

How the code is written and how work is planned and reviewed: [`docs/CODE_STANDARDS.md`](docs/CODE_STANDARDS.md) and [`docs/PROCESS.md`](docs/PROCESS.md). Releases are made by release-please from the commit prefixes; see [`CHANGELOG.md`](CHANGELOG.md).

## Contributing

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) for setup, tests, practice tasks and eval results. Issues open to everyone are labelled [`contributions welcome`](https://github.com/FarukValjevac/Harness-Lab/labels/contributions%20welcome); small ones also carry [`good first issue`](https://github.com/FarukValjevac/Harness-Lab/labels/good%20first%20issue). Security problems go through private reporting: see [SECURITY.md](SECURITY.md).

## Background

- To add the same parts around a coding agent in your own repository, use the [harness-engineering skill](https://github.com/FarukValjevac/agent-skills/tree/main/skills/harness-engineering): hooks for checks, a reviewer subagent, task specs, lessons and evals.
- [Harness engineering: the work around the model](https://faruk-valjevac.at/blog/harness-engineering/), the blog post behind this project
- Mitchell Hashimoto, [My AI Adoption Journey](https://mitchellh.com/writing/my-ai-adoption-journey), on engineering the harness
- OpenAI, [Harness engineering: leveraging Codex in an agent-first world](https://openai.com/index/harness-engineering/)
- Birgitta Böckeler, [Harness engineering for coding agent users](https://martinfowler.com/articles/exploring-gen-ai/harness-engineering.html), on guides and sensors
- Anthropic, [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)

## License

[MIT](LICENSE)

# harness-lab

A small, readable agent harness that makes a free local model do real work, and measures how much each part of the harness helps.

> **Agent = model + harness.** The model writes the code. The harness decides what the model sees, what it may do, how its work is checked, and what happens when it goes wrong. This repository is about the harness.

Everything runs on your own machine with free tools: a 3B coding model in [Ollama](https://ollama.com), a Docker sandbox, plain Python. No API keys, no agent framework, about 2,600 lines you can read in an afternoon.

## Why

A small model on its own guesses file contents, repeats the same failing edit forty times and calls the job done when it isn't. The same model inside a good harness reads before it edits, gets told when tests fail, is stopped when it loops, and is checked by a reviewer before anything is committed.

The [evals](#results) compare the bare model with the full harness, and with the full harness minus one part at a time, on the same tasks.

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

git clone https://github.com/FarukValjevac/harness-lab.git
cd harness-lab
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
| `harness ping` | Checks that the configured model answers. |
| `harness run WORKSPACE --task T.toml [--task …]` | Starts a job and works through the tasks feature by feature. |
| `harness run WORKSPACE --resume` | Continues an interrupted job. |
| `harness eval [--only bare,full] [--tasks …] [--repeat N]` | Runs the task suite for the configurations in [`evals.toml`](evals.toml) and writes a results table to `results/`. |
| `harness trace RUN_DIR` | Turns a trace into one HTML page. |
| `harness lessons [RUNS_DIR] [--workspace W]` | Writes `failures.md` and proposes rules for repeated failures. |

## Models

Any server that speaks the OpenAI chat-completions API works. Change [`harness.toml`](harness.toml) or set environment variables:

```sh
HARNESS_MODEL=qwen2.5-coder:7b uv run harness ping                                    # a bigger local model
HARNESS_PROVIDER=github HARNESS_MODEL=openai/gpt-4.1-mini GITHUB_TOKEN=$(gh auth token) uv run harness ping
```

GitHub Models has a free tier for every GitHub account (rate-limited). Local models also run in [LM Studio](https://lmstudio.ai) with `provider = "openai-compatible"` and its `base_url`.

**Context window:** Ollama loads models with 4,096 tokens by default and silently drops the start of longer prompts, including the instructions. The harness hands off to a fresh session at 75% of `context_tokens`. To give the model more room, raise both:

```sh
launchctl setenv OLLAMA_CONTEXT_LENGTH 8192 && brew services restart ollama
# and in harness.toml: context_tokens = 8192
```

## Results

Results are written by `harness eval` to [`results/`](results). The latest run:

<!-- results -->

## Safety

- Commands run in a throwaway Docker container with `--network none`, memory, CPU and process limits, and a timeout. Only allowlisted programs run; there is no shell.
- File tools cannot leave the workspace (`..`, absolute paths and symlinks are refused) and cannot touch `.git` or `.harness`.
- Web tools only fetch public http(s) addresses, so the agent cannot reach your machine or local network.
- Every workspace gets its own git repository; the harness never commits to or resets a repository it does not own.
- Traces never contain tokens or keys.

`sandbox.kind = "local"` runs commands directly on your machine without isolation. Only use it with models you trust.

## Development

```sh
uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest
```

Tests use a scripted fake model and never call a real model or the network. The one Docker test is skipped when Docker is not running.

## Background

- [Harness engineering: the work around the model](https://farukvaljevac.at/blog/harness-engineering/), the blog post behind this project
- Mitchell Hashimoto, [My AI Adoption Journey](https://mitchellh.com/writing/my-ai-adoption-journey), on engineering the harness
- OpenAI, [Harness engineering: leveraging Codex in an agent-first world](https://openai.com/index/harness-engineering/)
- Birgitta Böckeler, [Harness engineering for coding agent users](https://martinfowler.com/articles/exploring-gen-ai/harness-engineering.html), on guides and sensors
- Anthropic, [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)

## License

[MIT](LICENSE)

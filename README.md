# harness-lab

[![CI](https://github.com/FarukValjevac/Harness-Lab/actions/workflows/ci.yml/badge.svg)](https://github.com/FarukValjevac/Harness-Lab/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/FarukValjevac/Harness-Lab)](https://github.com/FarukValjevac/Harness-Lab/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

A small, readable agent harness that makes a free local model do real work, and measures how much each part of the harness helps.

**The result so far (WIP, work in progress):** in an early, small run, the same free 3B model passed **0 of 4** tasks on its own and **4 of 4** inside the harness. Later runs don't confirm this yet, and tests with harder tasks are under way ([results](#results)).

> **Agent = model + harness.** The model writes the code. The harness decides what the model sees, what it may do, how its work is checked, and what happens when it goes wrong. This repository is about the harness.

Everything runs on your own machine with free tools: a 3B coding model in [Ollama](https://ollama.com), a Docker sandbox, plain Python. No API keys needed (free hosted APIs are optional, see [Models](#models)), an agent loop on LangChain's `create_agent`, about 3,000 lines you can read in an afternoon.

## Why

harness-lab is a **proof of concept**. I wanted to see harness engineering work, not just read about it: can its ideas be built small, run for free on an ordinary laptop, and be checked by anyone?

**Why a 3B model.** On purpose. A strong model hides the problems a harness exists to solve. A 3B model guesses file contents, repeats the same failing edit and calls the job done when it isn't, so every part of the harness has visible work to do, and every fix shows up in the traces.

**Why it matters for top-tier models.** The harness doesn't depend on the model's size. It depends on clear rules, checks the agent can't skip, and someone reading the traces. Stronger models fail less often, but they take on far bigger jobs, where a mistake costs more and is just as invisible in the model's own answer. Done right, the same approach around a top-tier model is where the real leverage is.

The [evals](#results) compare the bare model with the full harness, and with the full harness minus one part at a time, on the same tasks.

## What's next: v2

v1 showed that a harness makes a weak model do real work. v2 asks the next two questions: does the harness still matter when the model is strong, and which parts? And can the harness improve itself, safely? **v2 is in progress.** The first pieces are in the code: the agent runs on LangChain's `create_agent`, `harness.models` builds a chat model for each role, and `harness.parts` holds the first parts as middleware ([example](examples/drop_in.py)). The plan:

- **Any model, one per role.** Claude, OpenRouter or a free local model, chosen for the worker, the reviewer, the judge, the screener and the improver. Built on LangChain and LangGraph.
- **Parts you can reuse.** Guides, checks, reviewer, citations, loop breaker, context reset, budget and screener as LangChain middleware you can drop into your own agent.
- **Long jobs that hold up.** A fresh worker per feature, failures handled in layers, and jobs that resume where they stopped.
- **Tasks no model has seen.** About 30 hard tasks on Lumen Collective, an invented solar cooperative with its own rulebook, next to v1's tasks kept as they are. Results with cost, time and noise, from a 3B model up to Opus.
- **Self-improvement behind a fence.** An improver proposes better configurations, better recipes for improving, and changes to the harness's own code. A person approves every proposal, a fixed rule keeps or rolls it back on held-out scores, and the improver can never change how it is judged.

Read the [spec](docs/V2_SPEC.md) and the [plan](docs/PLAN_V2.md), or pick up an issue from the [user stories](https://github.com/FarukValjevac/Harness-Lab/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22User%20Story%22). v1 stays available as the [`v1.3.0` release](https://github.com/FarukValjevac/Harness-Lab/releases/tag/v1.3.0), the last framework-free version.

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
    R -- approve --> J["Job<br/>commit · mark passed · progress note"]
    L -- context full --> H[Handoff note] --> S
    L -. every event .-> Tr[Trace] --> E[Evals · lessons]
```

The parts: an agent loop, tools locked to the workspace and a Docker sandbox, guides, checks the agent cannot skip,
citation checks, a reviewer, job memory, context reset, traces, evals and lessons. Those that steer, check or limit the
agent are the `parts` list in [`harness.toml`](harness.toml). Leave one out to switch it off, which is how the evals
measure what each one adds. What each part does and where its code is: [docs/HARNESS.md](docs/HARNESS.md).

## Quickstart

On a Mac with [Homebrew](https://brew.sh) and [Docker Desktop](https://www.docker.com/products/docker-desktop/) running:

```sh
brew install uv ollama
brew services start ollama
```

On Linux with systemd, tested on Ubuntu 24.04:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -fsSL https://ollama.com/install.sh | sh   # also starts Ollama as a service
curl -fsSL https://get.docker.com | sh          # Docker Engine, unless you have it
sudo usermod -aG docker "$USER"                 # then log out and in again
```

Then, on both:

```sh
ollama pull qwen2.5-coder:3b          # about 2 GB

git clone https://github.com/FarukValjevac/Harness-Lab.git
cd Harness-Lab
ollama create harness-coder -f Modelfile   # adds the 8192-token context window, see Modelfile
uv sync
uv run harness ping                   # checks the model answers and can call tools
```

Run the agent on a copy of the practice project:

```sh
cp -r practice/easy/workspace /tmp/textkit
uv run harness run /tmp/textkit --task practice/easy/tasks/slugify.toml
uv run harness trace runs/<the new run>   # open the printed HTML file in a browser
```

The first command in the sandbox builds a small Docker image with pytest, ruff, mypy and Hypothesis; after that, commands start in about a second.

## Commands

| Command | What it does |
|---|---|
| `harness ping` | Checks that the model of each role in `harness.toml` answers and can call tools, one line per role (the agent works only through tools). |
| `harness run WORKSPACE --task T.toml [--task …]` | Starts a job and works through the tasks feature by feature. A feature that fails is tried once more from a clean start (`max_attempts`), then left for a person, and the job goes on. The end lists what became of each feature and why. Refuses to start if the workspace has uncommitted changes, or an unfinished job (`--start-over` replaces it). |
| `harness run WORKSPACE --resume` | Continues an interrupted job from its last saved step, without counting a new attempt. Ctrl-C stops a job at once. Features left for a person stay with that person: to try them again, start a new job with their tasks. |
| `harness eval [--only bare,full] [--tasks …] [--repeat N] [--workers N]` | Runs the task suite for the configurations in [`evals.toml`](evals.toml) and writes a results table to `results/`. `--workers` runs several tasks at once, which [helps with a hosted model](docs/HARNESS.md#running-an-eval), hardly with a local one. `--split` runs one split of the hard tasks instead, which are still being made. |
| `harness study --models a,b [--repeat N] [--limit-usd X] [--workers N]` | Work in progress: runs the same configurations on the held-out hard tasks under each worker model named in [`study.toml`](study.toml), and writes one results file with [what each part adds to each model](docs/HARNESS.md#a-study-over-several-models). |
| `harness gen-tasks --kind K --seed N [--generator ROLE]` | Lets the model of a role write a candidate for a hard task on [Lumen Collective](practice/hard/workspace): spec, hidden tests, reference solution. It is written to `runs/candidates/` only if the solution passes the hidden tests and the untouched project fails them. |
| `harness trace RUN_DIR` | Prints a one-line summary of a trace and turns it into one HTML page. |
| `harness calibrate [--tasks …] [--repeat N] [--split eval\|held-out]` | Runs the candidates without the harness on the worker's model, three times each unless `--repeat` says otherwise. Those that the model fails in most runs join the hard tasks; [DATA.md](DATA.md) gets the outcome of every candidate that had all its runs. |
| `harness lessons [RUNS_DIR] [--workspace W]` | Writes `failures.md` and proposes rules for repeated failures. |
| `harness improve [--level code] [--approve ID \| --reject ID "reason" \| --stop \| --status \| --history]` | Work in progress: lets the `improver` model study failed runs of the hard tasks and propose a better [version](docs/HARNESS.md#rounds-of-improvement). Every proposal waits for your approval, then code measures it and keeps it or rolls it back. With `--level code` it proposes [changes to the parts' code](docs/HARNESS.md#rounds-that-change-the-code) instead, and a kept one becomes a local branch; nothing is pushed. |
| `harness versions [v001 v002]` | Lists the harness's [versions](docs/HARNESS.md#versions) with what changed and who approved it. With two names it shows the diff between them. |

## Models

Local Ollama is the default. The `[models.worker]` table in `harness.toml` can also name a model from Anthropic,
OpenRouter or any OpenAI-compatible server, and a `[models.reviewer]` table gives the reviewer its own model. To try a
model without changing the file:

```sh
HARNESS_PROVIDER=openrouter HARNESS_MODEL=<model id> OPENROUTER_API_KEY=... uv run harness ping
```

Providers, roles, context windows and rate limits: [docs/MODELS.md](docs/MODELS.md).

## Tracing to Langfuse

Optional, and off unless you set both keys. Every trace stays in `runs/` as before; [Langfuse](https://langfuse.com)
gets a copy once a run is over:

```sh
export LANGFUSE_SECRET_KEY=...   # the secret key of an API key
export LANGFUSE_PROJECT_ID=...   # the ID of the project the traces go to
export LANGFUSE_BASE_URL=https://us.cloud.langfuse.com   # only for another region or your own server
```

Without `LANGFUSE_BASE_URL`, traces go to `https://cloud.langfuse.com`, the EU region. The address must be https, or
http on your own machine.

- `harness run` sends its trace at the end, with one Langfuse session for each task. `harness eval` and
  `harness calibrate` send each run when it is over, as a session of its own. Runs that crashed or hit a limit are sent
  too. Not sent are a job that you stop with Ctrl-C or that ends in an unexpected error of the harness, an eval's runs
  that were cut off when you stopped it or it paused, and a run in which no task was started.
- Each session has the name of the run (for a job, it contains the name of the workspace folder), the configuration (in
  an eval) and the harness version as tags. The first two are sent as they are, so put no keys in them.
- It contains what the trace has from the start of the task: the goal, the system prompt, the model's answers, every
  tool call with its arguments and output (so text from your workspace), checks, reviews, tokens and costs. Tokens and
  keys are removed as in the trace itself.
- If an upload fails, a line on stderr says so, and the run and its result stay as they are. Ctrl-C while a finished job
  is being sent ends only the upload; in an eval it stops the eval.

## Results

**WIP (work in progress):** the final results are still to come. The table below is from an early, small run, and later
runs don't confirm it yet:

- The same model on all 12 tasks, on slower machines, passed almost none of them, with or without the harness. Most runs
  with the harness ended at the time or step limit.
- Stronger models pass almost all of these tasks without the harness too, so the tasks are too easy to show what it adds
  for them. Tests with harder tasks are under way.

The early run: qwen2.5-coder 3B with an 8,192-token context window, one run per task
([results file](results/2026-11-29-harness-coder-bare+full.md)):

| Harness | Passed | Code | Research | Avg steps | Avg time |
|---|---|---|---|---|---|
| bare | **0/4** (0%) | 0/3 | 0/1 | 5.2 | 1.4 min |
| full | **4/4** (100%) | 3/3 | 1/1 | 18.0 | 7.9 min |

In this run the bare model stopped after about five steps and declared the work done before it was made or tested. With
the full harness it couldn't finish until ruff, mypy, pytest and the reviewer agreed, and the hidden graders confirmed
the work.

The ablations (one part switched off at a time), what the runs show and what they don't show yet:
[results/README.md](results/README.md).

## Safety

- Commands run in a throwaway Docker container with `--network none`, memory, CPU and process limits, no right to create device files, and a timeout. Only allowlisted programs run; there is no shell. The workspace is writable there, but its `.git` and `.harness` are read-only.
- File tools cannot leave the workspace (`..`, absolute paths and symlinks that lead outside are refused), use only regular files and folders, and cannot touch `.git` or `.harness`. The harness itself keeps to the same limits when it reads or writes workspace files such as `AGENTS.md`, `docs/` and `harness-rules.toml`.
- Settings and traces stay out of the agent's reach: `harness run` stops when the `harness.toml` it would read or the traces folder (`--runs`, by default `runs/` in the current folder) is inside the workspace. No command uses a `harness.toml`, or a task suite or a folder for traces or results, that is in or below a folder where a job has run (one with `.harness/features.json`), or is reached through one: `run`, `ping`, `eval`, `lessons` and `trace` stop with an error. A workspace named through a link in such a folder must not lead out of it. Run them from a folder outside the workspace; if no job is open there any more, check what is in it, links included, and delete `.harness`.
- Web tools only fetch public http(s) addresses, and check every redirect again, so the agent cannot reach your machine or local network.
- Every workspace gets its own git repository; the harness never commits to or resets a repository it does not own. Its automatic commits do not run your git hooks, and it does not look inside repositories nested in the workspace.
- Files and pages can contain instructions planted for the agent. The optional part `Screener` has a second model read tool results first and warns the agent; it can miss some ([how it works](docs/HARNESS.md#untrusted-text)).
- Traces never contain tokens or keys.
- LangChain uploads every run to LangSmith, including the task and the workspace text the agent reads, when LangSmith tracing is switched on in the environment (such as `LANGSMITH_TRACING=true`). The harness's removal of tokens and keys covers only its own traces, not these uploads. Leave those variables unset to keep runs on your machine.
- With the Langfuse keys set, the traces of runs that are over, including text from the workspace, are sent to Langfuse ([what exactly](#tracing-to-langfuse)). Without them nothing is.
- With a hosted provider, everything the agent sends leaves your machine: the task, the files it reads and command output. Some free tiers may use that data to train their models. Use hosted providers only for code you are allowed to share, and check the provider's terms.

`sandbox.kind = "local"` runs commands directly on your machine without isolation. Only use it with models you trust.

## Development

```sh
uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest
```

Tests use a scripted fake model and never call a real model or the network. Docker tests are skipped when Docker is not running.

[`examples/drop_in.py`](examples/drop_in.py) shows the parts in `harness.parts` as plain LangChain middleware in a `create_agent` of your own: no other harness-lab code needed.

Releases are made by release-please from the commit prefixes; see [`CHANGELOG.md`](CHANGELOG.md).

## Docs

| Doc | What it covers |
|---|---|
| [docs/HARNESS.md](docs/HARNESS.md) | How the harness works, part by part |
| [docs/MODELS.md](docs/MODELS.md) | Providers, context windows and rate limits |
| [results/README.md](results/README.md) | Every eval result, with what it shows and what it doesn't |
| [docs/V2_SPEC.md](docs/V2_SPEC.md), [docs/PLAN_V2.md](docs/PLAN_V2.md) | What v2 is and how it is built |
| [docs/CODE_STANDARDS.md](docs/CODE_STANDARDS.md), [docs/PROCESS.md](docs/PROCESS.md) | How the code is written and how work is done |
| [AGENTS.md](AGENTS.md) | The instructions for coding agents |
| [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) | Contributing and reporting security problems |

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

The code is under [MIT](LICENSE); the practice data, everything in `practice/`, is under [CC-BY-4.0](practice/LICENSE) (credit: Faruk Valjevac, harness-lab).

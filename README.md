# harness-lab

[![CI](https://github.com/FarukValjevac/Harness-Lab/actions/workflows/ci.yml/badge.svg)](https://github.com/FarukValjevac/Harness-Lab/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/FarukValjevac/Harness-Lab)](https://github.com/FarukValjevac/Harness-Lab/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

A small, readable agent harness that works with any model, from a free local 3B model to Claude, measures how much each part of the harness helps, and can improve itself while a person keeps control.

## It worked: the harness improved itself

**Same model, better harness: Claude Haiku 5.5 went from 23% to 86%.** That is a large improvement for a small, cheap model (about 3 cents per task), and it came from one new rule.

| Claude Haiku 5.5, held-out hard tasks | Runs passed |
|---|---|
| Harness before the new rule | 5 of 22 (23%) |
| Harness with the new rule | **19 of 22 (86%)** |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/first-round-dark.svg">
  <img src="docs/images/first-round-light.svg" width="640" alt="Bar chart: Claude Haiku 5.5 passed 23% of its runs on the held-out hard tasks before the new rule and 86% after it.">
</picture>

**Keep in mind:** both rows are Haiku inside the harness, so this shows what the new rule added, not the harness against no harness ([that comparison](#results)). It is one round: 11 tasks, two runs each, before and after. The tasks were chosen because Haiku usually failed them, and many failed for the same reason, so don't expect a gain like this elsewhere. The maintainer's agent approved the rule, not a person. [The round](results/README.md#the-first-round-of-improvement) · [its record](results/rounds/r001.json) · [all results](results/STUDY.md)

**What the harness did:**

1. **It found the mistake.** Haiku had failed three of five practice runs. It read those three, and all had the same gap: the new code passed every other test, but the new module was missing from the project's import rules.
2. **It wrote a rule for it.** "When you add a new module, enter it in `harness-rules.toml`", with how to do it.
3. **It tested the rule.** Once the rule was approved, code measured it on tasks that Haiku had not seen while writing it, and kept it.

**It also catches mistakes while the model works.** In a later test, a reviewer, Haiku again, read the finished work and sent it back with reasons when something was wrong. With this reviewer Haiku passed 27 of 33 runs, without it 21 of 33. That is probably more than chance ([study](results/STUDY.md#what-each-part-adds)).

**A free local model, too.** On 29 November 2026, qwen2.5-coder 3B passed **0 of 4** tasks on its own and **4 of 4** inside the harness, with one run per task. The [results page](results/README.md#the-3b-model-with-and-without-the-harness) has the conditions, and the numbers of this model's later and larger runs.

**What's next:** a stronger model, Claude Sonnet 5.6, already passes nearly all of these tasks with the new rule in place, even with the harness's guides, checks, reviewer and context reset switched off. So the next question is whether the harness helps strong models on longer, harder jobs.

## What a harness is

> **Agent = model + harness.** The model writes the code. The harness decides what the model sees, what it may do, how its work is checked, and what happens when it goes wrong. This repository is about the harness.

By default everything runs on your own machine with free tools and no API key: a 3B coding model in [Ollama](https://ollama.com), a Docker sandbox, plain Python. A model from Anthropic, OpenRouter or any OpenAI-compatible server is a change of a few lines ([Models](#models)). The agent loop is LangChain's `create_agent`, and a job is a LangGraph graph that resumes where it stopped.

## Why

harness-lab is a **proof of concept**. I wanted to see harness engineering work, not just read about it: can its ideas be built small, run for free on an ordinary laptop, and be checked by anyone? v1 asked whether a harness helps a weak model at all. v2 asks whether it still matters when the model is strong, which parts do, and whether the harness can improve itself safely.

**Why start with a 3B model.** On purpose. A strong model hides the problems a harness exists to solve. A 3B model guesses file contents, repeats the same failing edit and calls the job done when it isn't, so every part of the harness has visible work to do, and every fix shows up in the traces.

**Why it matters for top-tier models.** I expect that a harness helps at any model size, though my runs don't show it for sure yet ([results](#results)). It depends on clear rules, checks the agent can't skip, and someone reading the traces. Stronger models fail less often, but they take on far bigger jobs, where a mistake costs more and is just as invisible in the model's own answer. That is where I expect the most from the same approach.

The [evals](#results) compare the bare model with the full harness, and with the full harness minus one part at a time, on the same tasks.

## What is in it

- **Any model, one per role.** The worker, the reviewer, the screener, the judge and the improver can each have their own, local or hosted.
- **Parts you can reuse.** Guides, checks, reviewer, citations, loop breaker, context reset, budget and more are [LangChain middleware](#the-parts-in-your-own-agent) that you can drop into your own agent.
- **Long jobs that hold up.** Each feature gets a fresh worker, a failed one is tried again from a clean start and then left for a person, and an interrupted job goes on where it stopped.
- **Evals with noise and cost.** Every part can be switched off and measured, over repeated runs, on v1's 12 easy tasks or on harder ones about Lumen Collective, an invented solar cooperative with its own rulebook ([how they were made](DATA.md)).
- **Self-improvement behind a fence.** A model proposes changes, a person approves each one, and a fixed rule keeps or drops it ([more](#self-improvement)).

How v2 was planned: the [spec](docs/V2_SPEC.md) and the [plan](docs/PLAN_V2.md). v1 stays available as the [`v1.3.0` release](https://github.com/FarukValjevac/Harness-Lab/releases/tag/v1.3.0), the last version without a framework.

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

The parts that steer, check or limit the agent are the `parts` list in [`harness.toml`](harness.toml). Leave one out to switch it off, which is how the evals measure what each one adds. What each part does and where its code is: [docs/HARNESS.md](docs/HARNESS.md).

## Quickstart

You need [uv](https://docs.astral.sh/uv/), [Docker](https://www.docker.com/products/docker-desktop/) running for the sandbox, and a model: a free local one, or an API key.

<details open>
<summary><b>On a Mac</b>, with <a href="https://brew.sh">Homebrew</a> and Docker Desktop</summary>

```sh
brew install uv
brew install ollama && brew services start ollama   # only for a local model
```

</details>

<details>
<summary><b>On Linux with systemd</b>, tested on Ubuntu 24.04</summary>

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -fsSL https://ollama.com/install.sh | sh   # only for a local model; also starts Ollama as a service
curl -fsSL https://get.docker.com | sh          # Docker Engine, unless you have it
sudo usermod -aG docker "$USER"                 # then log out and in again
```

</details>

Then, on both:

```sh
git clone https://github.com/FarukValjevac/Harness-Lab.git
cd Harness-Lab
uv sync
```

**Choose the model:**

- **Local, with Ollama.** Free, and the model runs on your machine. This is what `harness.toml` names already:

  ```sh
  ollama pull qwen2.5-coder:3b               # about 2 GB
  ollama create harness-coder -f Modelfile   # adds the 8192-token context window, see Modelfile
  ```

- **Anthropic.** Put the key into the environment with `export ANTHROPIC_API_KEY=...`, replace the `[models.worker]` table in `harness.toml`, and raise `context_tokens` in its `[harness]` table to `100000`:

  ```toml
  [models.worker]
  provider = "anthropic"
  model = "claude-haiku-5-5"
  max_tokens = 16000        # the model's thinking counts too
  ```

- **OpenRouter.** The same with `export OPENROUTER_API_KEY=...`, `provider = "openrouter"` and the id of a model that can call tools. Set `context_tokens` to what the model can read at once, or less.

Hosted models cost money, unless the provider says otherwise: [docs/MODELS.md](docs/MODELS.md) says how to set a spending limit.

**Check it, then run the agent** on a copy of the practice project:

```sh
uv run harness ping                       # the model answers and can call tools
cp -r practice/easy/workspace /tmp/textkit
uv run harness run /tmp/textkit --task practice/easy/tasks/slugify.toml
```

At the end it prints the path of an HTML file with everything that happened: open it in a browser. The 3B model often doesn't finish this task, and a run can take many minutes.

The first command in the sandbox builds a small Docker image with pytest, ruff, mypy and Hypothesis; after that, commands start in about a second.

## Commands

| Command | What it does |
|---|---|
| `harness ping` | Checks that the model of each role in `harness.toml` answers and can call tools, one line per role (the agent works only through tools). |
| `harness run WORKSPACE --task T.toml [--task …]` | Starts a job and works through the tasks feature by feature. A feature that fails is tried once more from a clean start (`max_attempts`), then left for a person, and the job goes on. The end lists what became of each feature and why. Refuses to start if the workspace has uncommitted changes, or an unfinished job (`--start-over` replaces it). |
| `harness run WORKSPACE --resume` | Continues an interrupted job from its last saved step, without counting a new attempt. Ctrl-C stops a job at once. Features left for a person stay with that person: to try them again, start a new job with their tasks. |
| `harness eval [--only bare,full] [--tasks …] [--repeat N] [--workers N]` | Runs the task suite for the configurations in [`evals.toml`](evals.toml) and writes a results table to `results/`. `--workers` runs several tasks at once, which [helps with a hosted model](docs/HARNESS.md#running-an-eval), hardly with a local one. `--split` runs one split of the hard tasks instead (`eval`, `held-out` or `tiny`). |
| `harness study --models a,b [--repeat N] [--limit-usd X] [--workers N]` | Runs the same configurations on the held-out hard tasks under each worker model named in [`study.toml`](study.toml), and writes one results file with [what each part adds to each model](docs/HARNESS.md#a-study-over-several-models). |
| `harness gen-tasks --kind K --seed N [--generator ROLE]` | Lets the model of a role write a candidate for a hard task on [Lumen Collective](practice/hard/workspace): spec, hidden tests, reference solution. It is written to `runs/candidates/` only if the solution passes the hidden tests and the untouched project fails them. |
| `harness trace RUN_DIR` | Prints a one-line summary of a trace and turns it into one HTML page. |
| `harness calibrate [--tasks …] [--repeat N] [--split eval\|held-out]` | Runs the candidates without the harness on the worker's model, three times each unless `--repeat` says otherwise. Those that the model fails in most runs join the hard tasks; [DATA.md](DATA.md) gets the outcome of every candidate that had all its runs. |
| `harness lessons [RUNS_DIR] [--workspace W]` | Writes `failures.md` and proposes rules for repeated failures. |
| `harness improve [--level code] [--approve ID \| --reject ID "reason" \| --stop \| --status \| --history]` | Lets the `improver` model study failed runs of the hard tasks and propose a better [version](docs/HARNESS.md#rounds-of-improvement). Every proposal waits for your approval, then code measures it and keeps it or rolls it back. With `--level code` it proposes [changes to the parts' code](docs/HARNESS.md#rounds-that-change-the-code) instead, and a kept one becomes a local branch; nothing is pushed. |
| `harness versions [v001 v002]` | Lists the harness's [versions](docs/HARNESS.md#versions) with what changed and who approved it. With two names it shows the diff between them. |

## Models

Each role has a table in `harness.toml`: `[models.worker]` does the work, and a reviewer, screener, judge or improver without a table of its own uses the worker's model. To try another worker without changing the file:

```sh
HARNESS_PROVIDER=openrouter HARNESS_MODEL=<model id> OPENROUTER_API_KEY=... uv run harness ping
```

Providers, roles, context windows and rate limits: [docs/MODELS.md](docs/MODELS.md).

## The parts in your own agent

Every part in [`harness.parts`](src/harness/parts) is ordinary LangChain middleware and needs nothing else from harness-lab:

```python
from langchain.agents import create_agent
from harness.parts import Budget, LoopBreaker, ToolErrors

# model: any LangChain chat model, tools: your own
agent = create_agent(model, tools=tools, middleware=[LoopBreaker(), Budget(max_calls=10), ToolErrors()])
```

[`examples/drop_in.py`](examples/drop_in.py) is a complete agent with them, for the local model. What each part does: [docs/HARNESS.md](docs/HARNESS.md).

## Self-improvement

**WIP (work in progress):** the first real round is [the result at the top](#it-worked-the-harness-improved-itself). The rule it added: a new module must also be entered in the project's import rules. The maintainer's agent approved it, not a person. Rounds with `--level code` ran too, but none led to a kept change yet ([why](results/README.md#the-first-rounds-on-the-code)).

`harness improve` runs one round. The `improver` model reads the failed runs of the hard tasks and proposes a change to the settings, to the worker's rules or, with `--level code`, to the code of the parts. What keeps it safe:

- **A person decides.** No change is measured or kept before you approve it, and a reason you give with a rejection goes back to the improver. With `--level code` the change is written and checked in the sandbox before you see it. Read it well: approved code runs on your machine, outside the sandbox and with your rights ([what it could do](docs/HARNESS.md#rounds-that-change-the-code)).
- **Code judges.** An approved change is measured on held-out tasks, of which the improver only sees averages. A fixed rule keeps it or rolls it back.
- **A fence.** No proposal may change the tasks, the graders, the evals, the sandbox or the rule itself. [`improve.toml`](improve.toml) lists the closed files; in `harness.toml` only a few tables are open.
- **A limit** on what a round may spend, in dollars or in minutes. Dollars need the [price](docs/MODELS.md#prices) in `harness.toml` of every model that is not from Ollama or OpenRouter.

A version that is kept becomes a folder in [`versions/`](versions), and its settings and rules are used from then on. Changed code becomes a local branch, and nothing is pushed. How a round works: [docs/HARNESS.md](docs/HARNESS.md#rounds-of-improvement).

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

- `harness run` sends its trace at the end, with one Langfuse session for each task. `harness eval`,
  `harness study`, `harness calibrate` and the evals of `harness improve` send each run when it is over, as a session of
  its own. Runs that crashed or hit a limit are sent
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

The clearest result so far is the round of self-improvement [at the top](#it-worked-the-harness-improved-itself). This
section is about another question: how much the harness adds compared with the same model without its guides, checks,
reviewer and context reset.

**WIP (work in progress):** that comparison is still open. These are later, separate runs
on the held-out hard tasks, with one attempt per task. The new rule is in place in both columns, because it stands in the
project's `AGENTS.md`, which the model can also open by itself:

| Model | Without those parts | Full harness |
|---|---|---|
| Claude Haiku 5.5 | 22 of 33 (67%) | **27 of 33 (82%)** |
| Claude Sonnet 5.6 | 21 of 22 (95%) | not measured in full |

- **Haiku** passed more with the harness, but the difference is not large enough to be sure, and most of it comes from the
  one research task. Of all parts, the reviewer seems to add the most.
- **Sonnet** left almost nothing for a harness to add on these tasks, so what it adds to a model of that size is still
  open.

What each part adds, per model, with every number: [results/STUDY.md](results/STUDY.md). What the runs show and what they
don't show yet: [results/README.md](results/README.md).

## Safety

- Commands run in a throwaway Docker container with `--network none`, memory, CPU and process limits, no right to create device files, and a timeout. Only allowlisted programs run; there is no shell. The workspace is writable there, but its `.git` and `.harness` are read-only.
- File tools cannot leave the workspace (`..`, absolute paths and symlinks that lead outside are refused), use only regular files and folders, and cannot touch `.git` or `.harness`. The harness itself keeps to the same limits when it reads or writes workspace files such as `AGENTS.md`, `docs/` and `harness-rules.toml`.
- Settings and traces stay out of the agent's reach: `harness run` stops when the `harness.toml` it would read or the traces folder (`--runs`, by default `runs/` in the current folder) is inside the workspace. No command uses a `harness.toml`, or a task suite or a folder for traces or results, that is in or below a folder where a job has run (one with `.harness/features.json`), or is reached through one: all commands that read them, such as `run`, `eval` and `improve`, stop with an error. Run them from a folder outside the workspace; if no job is open there any more, check what is in it, links included, and delete `.harness`.
- No job starts in a folder below another job's: `harness run` and `harness lessons --workspace` refuse a workspace that is below a folder where another job has run, or is reached through a link there. A workspace keeps its own job. In all these checks, a folder that cannot be looked at counts as one where a job has run. Use a copy of the files alone, without `.git` and `.harness`, in a folder outside; or, if no job is open in the outer folder any more, check what the workspace holds, its own `.git` and `.harness` included, and delete the outer `.harness`.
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

Releases are made by release-please from the commit prefixes; see [`CHANGELOG.md`](CHANGELOG.md).

## Docs

| Doc | What it covers |
|---|---|
| [docs/HARNESS.md](docs/HARNESS.md) | How the harness works, part by part |
| [docs/MODELS.md](docs/MODELS.md) | Providers, context windows and rate limits |
| [results/README.md](results/README.md) | The eval results, with what they show and what they don't |
| [results/STUDY.md](results/STUDY.md) | What each part adds, per model, and dollars per passed task |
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

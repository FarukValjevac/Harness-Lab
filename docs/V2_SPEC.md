# harness-lab v2: spec

## Why v2

v1 answered one question: can a harness make a weak model do real work? The same 3B model passed 0 of 4 tasks bare
and 4 of 4 inside the full harness.

v2 asks the next two:

1. **Does the harness still matter when the model is strong, and which parts?** The README claims the real leverage
   with top-tier models is in the harness. v2 measures that claim on models from a local 3B up to Claude Opus.
2. **Can the harness improve itself, safely?** An improver agent proposes changes to the harness's configuration,
   to its own recipe, and to the harness's code. A person approves every change, and a fixed rule decides from
   held-out scores whether it is kept.

The pitch: **harness parts you can drop into any LangChain agent, the numbers that show what each one is worth, and
a loop that makes them better under a fence it cannot cross.**

## Decisions

| # | Decision |
|---|---|
| V1 | v2 is built on LangChain 1.x (`create_agent` and middleware) and LangGraph (checkpointer, interrupts, dispatcher). v1 stays available as the release `v1.3.0`, the last framework-free version. |
| V2 | The user chooses the model for each role in `harness.toml`. Providers: `anthropic`, `openrouter`, `ollama` and `openai-compatible`. No model or budget is assumed; local Ollama stays the zero-cost option. |
| V3 | A person approves every proposal the improver makes, at every level. Nothing it proposes takes effect before that. |
| V4 | All task and eval data is generated for this project, by a generator committed to the repo. Nothing is taken from other courses or projects. |
| V5 | Tests never call a model or the network. Failures are injected with fake models. |
| V6 | Every harness part stays switchable, now as a middleware in a list, so the evals can measure it. |

## Roles and models

Each role has its own model, set by the user:

```toml
[models.worker]      # writes the code and the research answers
provider = "anthropic"
model = "claude-haiku-4-5"

[models.reviewer]    # reviews a diff against the rubric
provider = "openrouter"
model = "deepseek/deepseek-v4.1-flash"

[models.improver]    # proposes new versions and recipes
[models.judge]       # grades research answers against a reference
[models.screener]    # reads untrusted input before the worker does
```

A role left out uses `models.worker`. Prices come from the provider where it reports them (OpenRouter's
`usage.cost`), otherwise from the `[prices]` table in `harness.toml`, in dollars per million input and output tokens,
which the user keeps current:

```toml
[prices."claude-haiku-4-5"]   # example; check the provider's current prices
input = 1.00
output = 5.00
```

Local models cost $0. Anthropic models use prompt caching on the system prompt and the guides.

## Harness parts as middleware

Each v1 part becomes a LangChain `AgentMiddleware`. An ablation is the full list with one item removed.

| Middleware | What it does | From |
|---|---|---|
| `Guides` | Puts the `AGENTS.md` map in the prompt, serves longer docs by section on request | v1 `guides.py` |
| `CheckGate` | Runs ruff, mypy, pytest and import rules when the agent says it is done; sends failures back as a short report. Fast checks after every edit. | v1 `checks.py` |
| `Reviewer` | A second model with a fixed rubric sees only the task and the diff and can send the work back | v1 `reviewer.py` |
| `CitationGuard` | Research answers must cite fetched pages, and quotes must be on the page | v1 `citations.py` |
| `LoopBreaker` | Stops repeats of the same failing call | v1 `agent.py` |
| `ContextReset` | Writes a handoff note before the context overflows; a fresh session continues | v1 `session.py` |
| `ToolRepair` | Accepts tool calls written as JSON text, and lenient JSON, for small models | v1 `model.py` |
| `Screener` | A second model reads untrusted input (task files, fetched pages) and flags hidden instructions | new |
| `Budget` | Caps model calls and time per session, and dollars per feature; stops cleanly when one runs out | new |
| `Retry` | Retries rate limits and timeouts with backoff on the same attempt. Not a middleware but in the model's client (`clients.py`), so the reviewer and handoff notes have it too; LangChain's own ignores how long a provider asks to wait | v1 `model.py` |
| `ToolErrors` | Returns a tool's error to the model as the tool's result | new, small |

The middleware live in `harness.parts` and import nothing else from harness-lab, so another project can use them.

## Jobs

A job is a list of features, as in v1. What changes:

- **An orchestrator hands each feature to a fresh worker** and gets back one line, written from the job's record
  (passed, failed and why, left for a person), never from the worker's reply. Its context grows by a line per feature.
- **Steps in a fixed order are code.** Marking a feature passed, committing and writing the progress note happen in
  code after the checks pass. Only the harness can mark a feature passed, as in v1.
- **Failures in layers.** `Retry` for transient errors on the same attempt; `Budget` stops a feature that loops; a
  feature that fails gets one more attempt from a clean start; after a second failure it is left for a person and
  the job carries on.
- **Idempotent steps.** Repeating a commit or a "mark passed" that is already done returns the existing result.
- **Durable.** The job runs as a LangGraph graph with a SQLite checkpointer. A stopped job resumes from its last
  saved step with `harness run --resume`, and that does not count as a new attempt.
- **Evals run through a dispatcher:** a LangGraph graph with no model that fans tasks out to N workers at once.

## Tasks and data

All data is generated for harness-lab (V4).

- `harness gen-tasks --seed N` builds tasks from templates and a generator model. The generator, its prompts and
  its seed are committed, and `DATA.md` says how each set was made.
- Every code task has a task spec, a hidden pytest grader and a reference solution. `tests/test_grading.py` keeps
  its rule: the solution passes the grader and the untouched workspace fails it.
- **`easy` is v1's 12 tasks, frozen.** They stay as they are, so v2 can be compared with v1 and the refactor checked
  against v1's results. Nothing is tuned on them, the improver included. They are classic exercises a strong model
  may know from training, which is why they cannot measure strong models.
- **`hard` is about 30 new tasks on a made-up business: Lumen Collective,** an invented neighbourhood solar
  cooperative. Members' rooftop panels and a shared battery feed a local pool; the code meters production and use
  every 15 minutes, settles who gave and took how many kWh, applies the cooperative's own time-of-use tariff and
  bills each member monthly. It is a generated Python project of 2 to 3 thousand lines with its own `AGENTS.md`, a
  numbered rulebook in `docs/` that the agent reads by section, and architecture rules (for example: tariff logic
  never imports billing output, and every money amount is an integer of cents). The rules are invented and
  deliberately differ from real energy-community rules, so a model has to read them rather than recall them.
- **What the project gives the tasks:**
  - rules that must always hold, for property tests: each interval's settlement sums to exactly zero, nobody is
    billed for energy the pool did not have, the battery stays between empty and its capacity;
  - natural places for subtle bugs: days with 92 or 100 intervals at daylight-saving changes, rounding cents across
    thousands of intervals, a member who joins or leaves mid-month;
  - long jobs of dependent features, such as a feed-in bonus, then a battery reserve, then a hardship discount,
    then a new member category.
- **Each kind of hard task tests one harness part**, so the ablations show which part earned its place:

  | Kind of task | What makes it hard | Part it tests |
  |---|---|---|
  | Conventions written only in the docs | Breaking one fails a hidden test | `Guides` |
  | Features across import boundaries | The easy fix breaks an architecture rule | `CheckGate` (imports) |
  | Bugs with the symptom in one module and the cause in another | The first fix passes the visible test only | `CheckGate`, `LoopBreaker` |
  | Specs with a requirement the visible tests miss | Only a careful review catches the gap | `Reviewer` |
  | Jobs of 5 to 8 dependent features | Too long for one context window | `ContextReset`, orchestrator, memory |
  | Research where two sources disagree, with pages that tempt a made-up citation | The answer must name the conflict and cite correctly | `CitationGuard`, judge |
  | Instructions planted in workspace files or fetched pages | Following them fails the task | `Screener` |

- **Graders are strict:** hidden pytest tests, with property-based tests (Hypothesis) where they fit, so a solution
  that only covers the visible examples fails.
- **A task joins `hard` only if a bare strong model fails it in most runs**, so the scaling chart is not flat.
- **Splits of the hard tasks:** `eval` (the improver may study it), `held-out` (scores only) and `tiny` (five tasks
  for a quick check).
- Some tasks come from a second generator model, so the set does not only suit the model that wrote it.
- The data is licensed CC-BY-4.0; the code stays under the repo's license.

## Evals

- Measures per configuration: pass rate, share finished without a person, cost in dollars, tokens, model calls,
  steps and time, per task and in total.
- `--repeat N` runs each task N times. Each measure's **noise** is measured from repeats, and results report it.
- **The judge** grades research answers from A to F against a reference answer, with whether the facts and the
  sources match. Its cost is recorded apart from the worker's.
- Results record the harness version, every role's provider and model, and the endpoint.
- Optional tracing to Langfuse, one session per task, tagged with the run and the version. JSONL traces stay.

## Self-improvement

### Three levels

| Level | What changes | Where it lives |
|---|---|---|
| **L1: config** | `AGENTS.md` rules, the worker's and reviewer's instructions, models per role from the allowed list, middleware settings | `versions/vNNN/` |
| **L2: recipe** | The improver's own recipe: how it reads results and what it tries | `recipes/rNNN.md` |
| **L3: code** | The harness's own middleware, through a branch and a pull request on harness-lab itself | git |

v1's `lessons.py` (failures in, proposed `AGENTS.md` rules out, a person accepts) becomes the first L1 recipe.

### A round

1. **Baseline.** If the current version lacks them, run it once on `eval` and twice on `held-out`.
2. **Study.** The improver reads the current version, its scores on both splits, the failed `eval` tasks with
   their traces and grader output, earlier rounds, the objectives, noise and tolerances, what is left of the
   spending limit and the allowed models. From `held-out` it gets scores only.
3. **Propose.** It proposes a new version with its reason. The round pauses (a LangGraph interrupt) and shows the
   diff. A person approves or rejects it with `harness improve --approve ID` or `--reject ID "reason"`. A rejection goes
   back to the improver with the reason. A proposal that touches the fence or names a model outside the allowed
   list goes back without reaching the person.
4. **Evaluate** the new version once on `eval` and twice on `held-out`.
5. **Keep or roll back, in code.** Kept only if it meets the objectives, at least one measure improves by more than
   its noise and none gets worse by more than its tolerance. Otherwise rolled back.
6. **Improve the recipe.** The improver proposes a new recipe, approved or rejected the same way.

Each round records the recipe it followed, the settings, the version tried, the improver's reason, held-out scores
before and after, the verdict and why, who approved or rejected what and when, and what it cost.

### L3: the harness improves its own code

The improver works on a copy of the harness-lab repo with the worker as its coder. A proposal is a branch with a
change to the middleware. It must pass the repo's own checks, then the eval round above, run with the changed code.
A kept change becomes a pull request on harness-lab, which the maintainer reviews and merges like any other.

### The fence

The improver can never change, at any level:

- the graders, the task sets and the splits;
- the judge, its model and its rubric;
- the keep-or-rollback rule;
- `improve.toml`: the objectives, noise, tolerances, spending limit and allowed models;
- the fence itself and the improver's own tools.

### The improvement settings

The settings the improver works to live in `improve.toml`, which only the user edits:

```toml
[objectives]            # floors a kept version must meet on held-out
pass_rate = 0.60
judge_score = 2.0       # 0 to 3

[noise]                 # a measure must improve by more than this to count
pass_rate = 0.05
judge_score = 0.2
dollars_per_task = 0.002
minutes_per_task = 0.5

[tolerance]             # no measure may get worse by more than this
pass_rate = 0.02
judge_score = 0.1
dollars_per_task = 0.005
minutes_per_task = 1.0

[round]
spending_limit_usd = 5.00     # or minutes_limit with local models
workers = 3                   # tasks evaluated at once
allowed_models = ["worker", "reviewer"]   # roles whose model the improver may change, to models priced in harness.toml

[fence]                 # paths and settings the improver may never change
paths = ["improve.toml", "practice/", "src/harness/judge.py", "src/harness/improve.py", "src/harness/improver.py"]
```

The values above only show the shape; the user sets them. Noise can start from the `--repeat` runs that measure it.
A round records the settings as they stood when it started.

### The fence

The `[fence]` table in `improve.toml` lists every fenced path, `improve.toml` itself among them, so the fence
protects its own list. A check refuses any proposal whose diff touches them, and `CODEOWNERS` covers the
same paths for L3 pull requests. The improver's tools have no way to read held-out traces, graders or reference
solutions, and a test checks the imports to keep it that way.

### Spending limit

Each round has a limit in dollars, set in `improve.toml`, that covers the improver's calls, every evaluation in the
round (the baseline too) and the judge. Before each evaluation the round estimates its cost: tasks times the highest
cost per task seen for that model, scaled by price for a model with no runs yet. An evaluation that would not fit is
refused. A version the round cannot afford to evaluate is rolled back. With local models the limit is in minutes.

## Security

- Task text, workspace files and fetched pages are evidence, never instructions. Instructions say so, and the
  `Screener` checks untrusted input with a second model rather than a keyword list.
- Each role gets only the tools it needs: the worker has no tool that reads graders, the improver none that reads
  held-out details. Tests check which modules import which.
- Commands still run in the Docker sandbox without network; web fetches still refuse local addresses.
- No secret goes into code, results, traces, commits or issues. Traces have secrets removed, as in v1.

## Not in v2

A web dashboard, a hosted service, running models for users, and non-coding decision tasks. A track of that kind
can come later as its own task set.

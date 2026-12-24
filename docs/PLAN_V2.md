# Plan: harness-lab v2

Builds what `docs/V2_SPEC.md` describes. Each phase is a user story (`[US-NN]`) with sub-issues, one branch and one
pull request per sub-issue, as `CONTRIBUTING.md` asks. Each phase leaves `main` green and the README true.

Before phase 1: v1, the framework-free version, is the release `v1.3.0`, tagged by release-please; the README links to it.

## Phase 1: LangChain foundation

The same agent and the same results, on LangChain.

Build:
- `harness/models.py`: one function that builds a chat model for a role from `harness.toml`, for `anthropic`
  (`langchain-anthropic`, prompt caching on the system prompt), and `openrouter`, `openai-compatible` and
  `ollama` (`ChatOpenAI` with a base URL). `langchain-ollama` leaves out parts of the tool schemas, which small models
  need. Roles left out fall back to `worker`. Reads keys from the
  environment only.
- `harness/cost.py`: tokens and dollars per call, from the provider's reported cost or from the `[prices]` table in `harness.toml`.
- The agent loop on `create_agent`; v1's tools as LangChain tools, unchanged in what they allow.
- Tests move from `FakeModel` to LangChain's fake chat models, with a helper for scripted tool calls.
- `harness ping` checks each configured role.

Success criteria:
- [ ] Every v1 test has a v2 equivalent, and `uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest` passes.
- [ ] Tests: a role builds the right client for each provider; a missing role uses `worker`; a missing key names
      the variable; cost is taken from `usage.cost` when present and from `[prices]` otherwise; local is $0.
- [ ] `harness ping` passes on Ollama with `harness-coder`, and on Anthropic and OpenRouter when their keys are set (run by hand).
- [ ] `harness eval --only bare,full` on `harness-coder` gives the same pass counts as `results/2026-11-29-harness-coder-bare+full.md` (run by hand).

## Phase 2: Harness parts as middleware

Build:
- `harness/parts/`: `Guides`, `CheckGate`, `Reviewer`, `CitationGuard`, `LoopBreaker`, `ContextReset`, `ToolRepair`,
  `Budget`, `ToolErrors`, plus LangChain's own retry middleware. No module in `parts/` imports from the rest of harness-lab.
- `harness.toml`'s `[harness]` switches become the list of middleware; `evals.toml` configurations name middleware to drop.
- `examples/drop_in.py`: one of the parts used in a plain `create_agent` outside harness-lab.

Success criteria:
- [ ] One test file per middleware, on fake models: each does what its v1 part did (the v1 tests carried over), and `Budget` stops at its call and dollar caps.
- [ ] Test: removing a middleware from the list removes its effect, for each ablation in `evals.toml`.
- [ ] Test: `harness.parts` imports nothing from `harness` outside `parts/`.
- [ ] `examples/drop_in.py` runs with a fake model in a test.
- [ ] The full ablation run on `harness-coder` matches v1's ablation results within noise (run by hand).

## Phase 3: Jobs on LangGraph

Build:
- `harness/job.py` as a LangGraph graph: an orchestrator that hands each feature to a fresh worker, and code steps
  for checks, marking passed, commit and progress note. One-line outcomes from the job record.
- Attempts per feature: one retry from a clean start, then `left_for_person`; the job carries on.
- Idempotent commit and mark-passed.
- SQLite checkpointer; `harness run --resume` continues a stopped job without counting a new attempt.
- `harness/dispatch.py`: a graph with no model that runs eval tasks on N workers at once (`--workers N`).

Success criteria (fake models):
- [ ] Test: a worker that raises does not stop the job; the feature is tried once more and passes.
- [ ] Test: a feature that fails twice is `left_for_person`, and the next feature still runs.
- [ ] Test: a job stopped mid-feature resumes from its last saved step, with the same attempt count.
- [ ] Test: running mark-passed or commit twice changes nothing the second time.
- [ ] Test: the orchestrator's outcome line comes from the record, even when the worker's reply says otherwise.
- [ ] Test: the dispatcher runs 6 tasks on 3 workers and records all 6; one task that raises does not stop the others.
- [ ] A real job of three practice tasks, stopped with Ctrl-C and resumed, finishes (run by hand).

## Phase 4: Task suite v2

Build:
- v1's 12 tasks move to `practice/easy/`, unchanged and frozen.
- The hard practice project in `practice/hard/workspace/`: Lumen Collective, the invented solar cooperative from the
  spec, about 2 to 3 thousand lines with its own `AGENTS.md`, numbered rulebook and architecture rules. Generated,
  then reviewed by hand.
- `harness/gen.py` and `harness gen-tasks --seed N --kind <kind> --generator <role>`: builds candidate tasks (spec,
  hidden grader, reference solution) for one kind of task from the spec's table, from templates and a generator model.
- Graders with Hypothesis property tests where they fit.
- `harness calibrate`: runs candidates bare on a chosen strong model and admits to `hard` only those it fails in most runs.
- Splits in `practice/hard/splits.toml`: `eval`, `held-out`, `tiny`. Held-out graders live under `practice/hard/held-out/`.
- Planted-instruction tasks, and the `Screener` middleware.
- `DATA.md` and the CC-BY-4.0 license for `practice/`.

Success criteria:
- [ ] `tests/test_grading.py` passes for every task in every tier: the solution passes, the untouched workspace fails.
- [ ] Test: the `easy` tasks, graders and solutions are byte-for-byte v1's (a checksum test).
- [ ] Test: `gen-tasks` with a fake generator and a fixed seed writes the same files twice.
- [ ] Test: a candidate the bare model passes is not admitted to `hard`.
- [ ] Test: a solution that only covers a grader's visible examples fails its property tests (one example task).
- [ ] Test: the `Screener` flags a planted instruction that a keyword list misses (fake screener model), and the worker sees the flag.
- [ ] About 30 `hard` tasks, at least 3 of each kind in the spec's table, split between `eval`, `held-out` and
      `tiny`, each admitted by a real `harness calibrate` run recorded in `DATA.md`.
- [ ] No file in `practice/` comes from another project; `DATA.md` says how each set was made.

## Phase 5: Evals v2

Build:
- Measures: pass rate, share finished without a person, dollars, tokens, model calls, steps and time.
- `--repeat N` and noise per measure; results show it.
- `harness/judge.py`: grades research answers A to F against a reference; its cost recorded apart.
- Results record the harness version, every role's provider and model, and the endpoint.
- Optional Langfuse tracing, off unless its keys are set.

Success criteria:
- [ ] Tests: noise from repeated fake runs; cost totals add up per task and per configuration; the judge's cost is kept apart.
- [ ] Test: the judge's grade is parsed into a letter and a score, and an answer that could not be graded is left out of the average.
- [ ] Test: with no Langfuse keys, nothing is sent and no error is raised.
- [ ] A `results/` file from a real `--repeat 3` run on `tiny`, with noise shown (run by hand, model of the user's choice).

## Phase 6: Self-improvement, L1 and L2

Build:
- `versions/v001/` (the current config, from `harness.toml` and `AGENTS.md`) and `recipes/r001.md` (from v1's lessons).
- `harness/improve.py`: a round as a LangGraph graph with a SQLite checkpointer; baseline, study, propose, evaluate,
  keep or roll back, improve the recipe. Each proposal pauses at an interrupt.
- `harness/improver.py`: the improver agent and its tools `read_results`, `propose_change`, `run_evaluation`,
  `propose_recipe`. Its tools reach `eval` details and `held-out` scores only.
- `improve.toml` (objectives, noise, tolerances, spending limit, allowed models, and the `[fence]` table) and the
  fence check; `CODEOWNERS` for the fenced paths.
- `harness improve` to start a round, `harness improve --approve`, `--reject "reason"`, `--stop`, `--status`.
- The spending limit with its estimate before each evaluation.
- `harness improve --history`: every version tried, its held-out scores and verdict, as a table and an SVG chart in `results/`.

Success criteria (fake models):
- [ ] Test: a round pauses at a proposal and does nothing until it is approved; a rejection reaches the improver with its reason.
- [ ] Test: a proposal that touches a fenced path, or names a model outside the allowed list, is returned to the improver without reaching the person.
- [ ] Tests of the keep rule: kept when one measure improves beyond noise and none worsens beyond tolerance; rolled
      back when below an objective, when a measure worsens beyond tolerance, or when no measure improves beyond noise.
- [ ] Test: an evaluation whose estimate exceeds what is left of the limit is refused, and the version is rolled back.
- [ ] Test: a round stopped before its verdict leaves the current version unchanged; a round resumed after a restart continues from the interrupt.
- [ ] Test: the improver's modules cannot import anything under `practice/held-out/`.
- [ ] One real round on `tiny`, with the user's chosen models and limit, recorded in `results/` (run by hand).

## Phase 7: Self-improvement, L3

Build:
- `harness improve --level code`: the improver works on a clean copy of harness-lab, with the worker as its coder,
  limited to `src/harness/parts/`.
- The changed code must pass the repo's checks, then a round's evaluations using that code.
- A kept change is written as a branch and a pull request description for the maintainer to open and review. Nothing is pushed by the harness.

Success criteria:
- [ ] Test: a code proposal outside `src/harness/parts/`, or touching a fenced path, is refused.
- [ ] Test: a code proposal that fails ruff, mypy or pytest never reaches the evaluations.
- [ ] Test: the round's evaluations import the changed copy, not the installed harness.
- [ ] One real L3 round, recorded in `results/`, whatever its verdict (run by hand).

## Phase 8: The scaling study and the README

Build:
- `harness study`: runs the ablations on `held-out` for a list of worker models the user chooses, with `--repeat`.
- A results write-up: what each part adds at each model size, dollars per passed task, and the version history from self-improvement.
- The README rewritten for v2: the pitch, the Quickstart for local, Anthropic and OpenRouter, the parts as a library, self-improvement and its fence.

Success criteria:
- [ ] Every number in the README and the write-up comes from a file in `results/`.
- [ ] The Quickstart works from a fresh clone on a Mac, with Ollama alone and with an Anthropic key alone (run by hand).
- [ ] `AGENTS.md` and `CONTRIBUTING.md` describe v2's layout, commands and how to add a task, a part and a recipe.

## Open points for your review

- **v1 is the release `v1.3.0`.** release-please tags every release, so no separate `v1.0` tag is needed.
- **One package or two.** The plan keeps `harness.parts` inside harness-lab. Publishing it to PyPI as its own
  package can wait until the parts are stable.
- **The hard practice project** is generated, then reviewed by hand before any task is built on it. That review is
  the slowest step in phase 4.
- **Real runs cost money with hosted models.** Every "run by hand" criterion uses the models you choose; with only
  local models they cost nothing but time.
- **L3 is the most experimental phase.** If phase 6 shows small or noisy gains, L3 can move to after the study.

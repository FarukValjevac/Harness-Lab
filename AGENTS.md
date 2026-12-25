# AGENTS.md

harness-lab is a small Python agent harness on LangChain and LangGraph: a model of the user's choice, from a free local
3B model to a strong hosted one, does coding and research work inside it. Evals measure what each part of the harness
adds by switching parts off, and the harness can improve itself behind a fence, with a person who approves every
proposal.

## Docs

Read these before you plan or change anything; open the others when the work touches them.

- `docs/CODE_STANDARDS.md`: how the code is written. A change that breaks one is not ready, even when CI is green.
- `docs/PROCESS.md`: how work is planned, built and reviewed.
- `docs/V2_SPEC.md` and `docs/PLAN_V2.md`: what v2, the current version, is and how it was planned (user stories US-11
  to US-18).
- `docs/HARNESS.md`: how the harness works, part by part.
- `CONTRIBUTING.md`: setup, tests, results, pull requests, and how to add a hard task, a part or a recipe.

## Commands

| Task | Command |
|---|---|
| Install (Python and all dependencies, from `uv.lock`) | `uv sync` |
| Lint | `uv run ruff check` |
| Format check (fix with `uv run ruff format`) | `uv run ruff format --check` |
| Type check (strict, `src/` and `tests/`) | `uv run mypy` |
| All tests (no model, no network) | `uv run pytest` |
| Tests as CI (without Docker) | `uv run pytest -m "not docker"` |
| One test file / one test | `uv run pytest tests/test_grading.py` / `uv run pytest tests/test_grading.py::<name>` |
| The hard practice project's own checks | In `practice/hard/workspace`: `uv run ruff check`, `uv run ruff format --check`, `uv run mypy .`, `uv run pytest` |
| The parts' effect without a model | `uv run pytest tests/test_evals.py` |
| Each role's model reachable and can call tools | `uv run harness ping` (needs Ollama or a hosted API) |

## Layout

- `src/harness/agent.py`: one session: the agent on `create_agent` with the configured parts as its middleware.
- `src/harness/parts/`: middleware for any LangChain agent, one module per part: guides, check gate, reviewer,
  screener, citations, loop breaker, context reset, budget, tool repair, tool errors, history trimming. Imports
  nothing else from harness-lab.
- `src/harness/tools/`: file tools (workspace only), `shell.py` (allowlist, Docker sandbox), `web.py` (public addresses
  only).
- `src/harness/task.py`, `checks.py`: task specs and prompts, the checks run in the workspace.
- `src/harness/job.py`, `checkpoint.py`, `repo.py`: the job as a LangGraph graph with its record and notes, the file
  that keeps its last step, and the harness's own git.
- `src/harness/trace.py`, `evals.py`, `results.py`, `grading.py`, `lessons.py`: traces, eval runner, measures and
  results files, hidden graders, lessons.
- `src/harness/study.py`: the same configurations under several worker models, with one spending limit and results file.
- `src/harness/langfuse.py`: sends finished traces to Langfuse when its keys are set; nothing goes there otherwise.
- `src/harness/judge.py`: a model that grades research answers against a reference; its grade never decides a pass.
- `src/harness/dispatch.py`: runs eval tasks on several workers at once.
- `src/harness/gen.py`, `calibrate.py`: a template per kind of hard task, from which a model writes candidates, and the
  rule by which they join the hard tasks.
- `src/harness/fence.py`: reads `improve.toml` and refuses a proposal that touches the fence or changes a setting that
  it may not change.
- `src/harness/improver.py`: the model that proposes better versions and recipes: its goal, its tools and all it may
  read.
- `src/harness/improve.py`: a round of improvement as a LangGraph graph that stops at every proposal until a person
  decides, and the rule that keeps a new version or rolls it back, from the runs on the held-out tasks.
- `src/harness/rounds.py`: what rounds keep on disk: new versions and recipes, measurements in `runs/improve/` and a
  record of every round in `results/rounds/`.
- `src/harness/improve_code.py`: a round's changes to the harness's own code: the copies it works in, the coder, which
  files may change, the repository's checks, and the branch with its description for a change that is kept.
- `src/harness/session_process.py`: runs one agent session in a process of its own with the code of such a copy, and
  checks all that it reports.
- `src/harness/purse.py`: what a round has spent, what a new evaluation would cost, and the limit that it keeps.
- `src/harness/history.py`: the table and the SVG chart of all versions that rounds have tried.
- `src/harness/config.py`, `models.py`, `clients.py`, `cost.py`, `cli.py`: settings from `harness.toml` and env,
  a chat model per role, the providers' clients, what each call cost, commands.
- `practice/easy/`: the eval suite, v1's tasks: `workspace/` project, `tasks/`, hidden `graders/`, reference
  `solutions/`. Frozen byte for byte: never edit, add or remove a file there.
- `practice/hard/`: the hard tasks, in the same folders, with `setups/` and `origins/`. Its `workspace/` is Lumen
  Collective, with an environment and checks of its own.
  `practice/hard/splits.toml` says which tasks the improver may study (`eval`) and which are `held-out`, with their
  answers in `practice/hard/held-out/`.
- `DATA.md`: how the practice data was made and checked. `practice/LICENSE`: CC-BY-4.0 for all of `practice/`; the
  code is MIT.
- `harness.toml`: settings and the list of `parts` in use. `evals.toml`: the configurations an eval compares, each
  with the parts it drops. `study.toml`: the worker models that `harness study` can compare.
- `improve.toml`: what a change to the harness has to achieve, what a round may cost, and the fence: the paths that no
  proposal may change. Only the maintainer edits it. `.github/CODEOWNERS` names the same paths.
- `versions/`: versions of the settings and of the worker's rules, each with what changed, why and who approved it; read
  by `src/harness/versions.py`. `recipes/`: how the improver works, as text it follows.
- `results/`: eval results, written by `harness eval` and `harness study`, with `results/README.md` explaining them.
  `runs/`: traces, ignored by git.
- `docs/`: how the harness works (`HARNESS.md`), models (`MODELS.md`), v2 (`V2_SPEC.md`, `PLAN_V2.md`), code standards
  and process.
- `examples/`: the parts in an agent of your own. `Modelfile`: the default local model with its context window.
- `.github/`: CI, Dependabot, issue forms, and release-please's config and manifest.
- `tests/`: a `test_<module>.py` for most modules, those of the parts in `tests/parts/`; `ScriptedModel`
  (`tests/scripted.py`) replays a script.

## Tech stack

- Python 3.12, uv, ruff, mypy strict, pytest, Hypothesis for graders.
- Runtime: `httpx`, `pydantic`, LangChain 1.x (`langchain`, `langchain-anthropic`, `langchain-openai`) and LangGraph
  with its SQLite checkpointer. Nothing else without maintainer sign-off.
- Models: Ollama locally by default; Anthropic, OpenRouter and any OpenAI-compatible server when configured.
- Sandbox: Docker, without network.

## Conventions

- Ruff (line length 120) and mypy strict; every function typed.
- Tests never call a real model or the network; Docker tests are marked `docker`.
- Every harness part is a name for the `parts` list of `harness.toml`, so an eval can drop or add it. A new part also
  needs a probe in `tests/test_evals.py` that shows its effect.
- A code task needs a hidden grader and a reference solution, a hard research task facts and a reference answer;
  `tests/test_grading.py` checks them.
- Results in `results/` and the README come only from real runs; never edit or invent numbers.
- Commits and pull request titles: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `ci:`, `chore:`, imperative,
  under 72 characters. One issue, one branch (`<issue>-<slug>`), one pull request with `Closes #<issue>`.
- Never expose a secret: no tokens, keys, `.env` contents or private data in code, results, commits or issues.
- Practice data is generated for harness-lab or written for it; nothing is copied from other projects.

## Definition of done

`uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest` passes, the diff has been reviewed
against `docs/CODE_STANDARDS.md`, and the README matches the change. Details: `docs/PROCESS.md` and `CONTRIBUTING.md`.

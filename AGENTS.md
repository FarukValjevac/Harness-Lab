# AGENTS.md

harness-lab is a small Python agent harness (about 2,800 lines) that makes a free local 3B model do real coding and
research work, and evals that measure what each part of the harness adds by switching parts off.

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
| Model reachable and can call tools | `uv run harness ping` (needs Ollama or a hosted API) |

## Layout

- `src/harness/agent.py`, `session.py`: the agent loop and context reset with handoff notes.
- `src/harness/tools/`: file tools (workspace only), `shell.py` (allowlist, Docker sandbox), `web.py` (public addresses only).
- `src/harness/guides.py`, `checks.py`, `citations.py`, `reviewer.py`, `job.py`: guides, checks, citation check,
  reviewer, job memory.
- `src/harness/trace.py`, `evals.py`, `grading.py`, `lessons.py`: traces, eval runner, hidden graders, lessons.
- `src/harness/config.py`, `model.py`, `cli.py`: settings from `harness.toml` and env, the model client, commands.
- `practice/`: the eval suite: `workspace/` project, `tasks/`, hidden `graders/`, reference `solutions/`.
- `harness.toml`: settings, every part switchable. `evals.toml`: the configurations an eval compares.
- `results/`: eval results, written by `harness eval`. `runs/`: traces, ignored by git.
- `tests/`: one `test_<module>.py` per module; `FakeModel` (`harness.model`) replays a scripted model.

## Conventions

- Ruff (line length 120) and mypy strict; every function typed.
- Tests never call a real model or the network; Docker tests are marked `docker`.
- Every harness part stays switchable in `harness.toml`, so evals can measure it.
- A practice task needs a task, a hidden grader and a reference solution; `tests/test_grading.py` checks code tasks.
- Results in `results/` and the README come only from real runs; never edit or invent numbers.
- Commits and pull request titles: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `ci:`, `chore:`, imperative,
  under 72 characters. One issue, one branch (`<issue>-<slug>`), one pull request with `Closes #<issue>`.
- Never expose a secret: no tokens, keys, `.env` contents or private data in code, results, commits or issues.

## Definition of done

`uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest` passes, and the README matches the
change. Details: `CONTRIBUTING.md`.

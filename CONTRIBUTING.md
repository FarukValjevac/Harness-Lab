# Contributing

Contributions are welcome. harness-lab asks one question: how much does each part of an agent harness help a small,
free model do real work? Most contributions fall into a few groups: adding a practice task, running evals and adding
results, improving a part of the harness, improving the docs, or fixing a bug.

Setup should never be the hard part. Tests need no model, no network, no API key and no `.env` file.

## Picking an issue

Every issue open to contributors, first-time or returning, is labelled
[`contributions welcome`](https://github.com/FarukValjevac/Harness-Lab/labels/contributions%20welcome). The small,
easy ones also carry [`good first issue`](https://github.com/FarukValjevac/Harness-Lab/labels/good%20first%20issue),
a good place to start. To take an issue, comment that you take it and start working; you do not need to wait for
permission. An issue someone has taken in a comment is theirs, so pick one nobody has claimed. If you stop working on
an issue, say so in a comment and it becomes free again. Take an issue only when you can finish it soon: open a pull
request within 12 hours of your comment. Without one, the issue is unassigned and becomes free again. Issues that
need a long eval run say so; for those, comment when you start and post the results when the run is done.

Larger work is planned as a user story (label `User Story`, title `[US-NN] ...`) with sub-issues (label `Issue`,
title `[US-NN-MM] ...`). Pick a sub-issue, not the story.

## Development loop

You need one thing: [uv](https://docs.astral.sh/uv/). It installs Python and every dependency, pinned in `uv.lock`,
on first use.

```sh
git clone https://github.com/FarukValjevac/Harness-Lab.git
cd Harness-Lab
uv sync
uv run ruff check              # lint, same as CI
uv run ruff format --check     # format check (fix with uv run ruff format)
uv run mypy                    # strict type check
uv run pytest                  # all tests, a few seconds
```

CI runs the same commands on every pull request (without the Docker tests). You do not have to run them yourself
before pushing; if a check fails, its log says what to fix.

### What you need only for real runs

- **A model.** Tests use a scripted fake model. To run the agent or an eval, you need [Ollama](https://ollama.com)
  with `qwen2.5-coder:3b` (see the README's Quickstart), or a free hosted API (see [docs/MODELS.md](docs/MODELS.md)).
- **Docker.** Commands the agent runs go into a throwaway container. The Docker tests are skipped when Docker is
  not running.

## Tests

Every pull request should include a test and keep the suite green.

- One `tests/test_<module>.py` per module in `src/harness/`, and `tests/parts/test_<part>.py` for the parts.
- Tests never call a real model or the network. Use `ScriptedModel` from `tests/scripted.py`, which replays
  a scripted conversation (`tests/test_agent.py` shows how).
- A test that needs Docker is marked `@pytest.mark.docker`.

## Practice tasks

The eval suite, `practice/easy/`, is v1's 12 tasks: a small project (`workspace/`), task specs (`tasks/`), hidden graders
(`graders/`) and reference solutions (`solutions/`). It is frozen, so that v2 can be compared with v1's results: a test
fails when any file in it is changed, added or removed.

New tasks belong to the hard tier, on the larger project in `practice/hard/workspace/`. There are none yet; the issues of
[US-14](https://github.com/FarukValjevac/Harness-Lab/issues/100) plan them. The project has its own environment: run its
checks from its folder (`uv run ruff check`, `uv run ruff format --check`, `uv run mypy .`, `uv run pytest`).
[DATA.md](DATA.md) says how the data was made. `uv run harness gen-tasks --kind K --seed N` lets a model write a candidate;
it needs a strong one, with `max_tokens` high enough for a whole task (16,000 or more). `uv run harness calibrate` then runs
the candidates bare and admits those that the model fails in most runs. Give the worker enough `max_tokens` for that: a
reply cut off counts as the model's last word. With too few `max_steps` or `max_minutes`, runs only stop early.

A task needs no harness code. The easy tasks show the format:

- **A code task** is three files with the same id: `tasks/<id>.toml` (`id`, `goal`, `acceptance`),
  `graders/<id>.py` (hidden pytest tests the agent never sees) and `solutions/<id>.toml` (`[[edit]]` entries that
  solve it). `roman` is an example. A hard task may also have `setups/<id>.toml`: edits made before the agent starts,
  such as a planted bug.
- A hard task is also named in `practice/hard/splits.toml`, in either `eval` or `held-out`. The grader, solution and setup
  of a held-out task go into `practice/hard/held-out/`, in the same folders. `harness eval --split eval` runs one split.
- **A long job** is a code task with several `[[features]]` in its `tasks/<id>.toml`, each with an `id`, `goal` and
  `acceptance` of its own. The harness gives them to a fresh session one by one, in this order, so a later feature may
  build on an earlier one and names what it needs of it. Every feature has its own hidden tests,
  `graders/<job>.<feature>.py`; the solution is one file for the whole job. The job passes when the project at the end
  passes all of them. `harness run --task` accepts such a file too.
- **A research task** is `tasks/<id>.toml` with `kind = "research"` and `graders/<id>.toml` with the `facts` the
  answer must contain. `research-python` is an example. A hard one also has a `reference`: a right answer with its
  sources, for the judge.
- `tests/test_grading.py` checks the easy code tasks, and every code task has to meet the same rule: its reference
  solution must pass its grader, and the untouched workspace must fail it. For a research task, check by hand that the
  facts are on the cited public page.

Rules for every task: the acceptance criteria say what the graders check, without giving the tests away; a research
task has facts that are stable and on a public page. A hard task is one that a strong model without the harness fails
in most runs; the maintainer measures that with `harness calibrate`, so you need no such model. A run that a limit
or a crash ended does not count as a failure of the model. A place and a check for the files of hard tasks
come with the issues above: until then, propose a task with the
[task form](https://github.com/FarukValjevac/Harness-Lab/issues/new?template=task.yml).

Everything in `practice/` is licensed under [CC-BY-4.0](practice/LICENSE), the code outside it under [MIT](LICENSE). By
contributing a task you agree to publish it under CC-BY-4.0: anyone may use and change it, also commercially, if they
give credit (name "Faruk Valjevac, harness-lab"). So contribute only what was made for harness-lab and is yours to
license, nothing copied from other projects, courses or benchmarks, and say in the pull request how it was made (by
hand, or with which model and prompt) for [DATA.md](DATA.md).

## Eval results

Results are files in `results/`, written by `harness eval`. A pull request that adds results:

- adds the file `harness eval` wrote, unedited, and names the model, provider, machine and the exact command;
- updates [results/README.md](results/README.md), and the README's Results section only when the new run changes
  what the README claims;
- never includes traces with private data: `runs/` is ignored by git.

A result from one run per task is a signal, not a finding. Say how many repeats you ran.

## Pull requests

- The pull request form asks what you change and why, and how you tested it.
- Never expose a secret: no tokens, keys, passwords, `.env` contents, private repository names, local paths or
  private contact data in code, tests, results, docs, commits, issues, pull requests or pasted logs. Test data uses
  made-up values. If you find a secret, do not repeat it anywhere; report it privately as
  [SECURITY.md](SECURITY.md) describes.
- Keep each pull request to one change. Small pull requests get reviewed and merged faster.
- Use prefixed commit messages: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `ci:`, `chore:`.
- Keep the code minimal and readable: the project is meant to be read in an afternoon. If the same result works with
  less code, prefer less code.
- Every part of the harness is a name in the `parts` list of `harness.toml`, so an eval can drop it and measure it.
- Update the README when the change is visible to users; it describes only what works today.
- Every pull request needs green CI and a review before it is merged. The maintainer or one of the maintainer's agents
  merges it; the maintainer's approval also merges it by itself (`.github/workflows/auto-merge.yml`). A push after the
  review needs a new look.
- Releases: release-please keeps one release pull request (`chore: release x.y.z`) up to date with the merged
  `feat:` and `fix:` commits, which is why pull request titles need their prefix. The
  maintainer's agents merge it once it has been reviewed (the version and the changelog match what was merged) and CI
  is green. The merge creates the tag and the GitHub release; nobody pushes a tag by hand.
- Dependabot's monthly pull requests are squash merged automatically once CI passes
  (`.github/workflows/auto-merge.yml`).
- Pull requests are squash merged: your commits become one commit on `main`, titled with the pull request's title,
  so give the pull request a prefixed title.

## AI-assisted contributions

AI-assisted pull requests are welcome. The bar is the same as for any other pull request: you are responsible for
what you submit.

If you work with a coding agent, point it to [AGENTS.md](AGENTS.md): the commands, layout and checks it must pass.

- **Understand your diff.** If a reviewer asks why a line is there, you should be able to answer.
- **Test it for real.** For a harness change, run the agent once on a practice task, not only the tests.
- **Keep it scoped.** Remove unrelated reformatting and renames before you open the pull request.
- **No invented results.** Every number in `results/` and the README comes from a run you did. A made-up result is
  worse than none: the project exists to measure.

You do not need to label a pull request as AI-assisted. Pull requests that are clearly unreviewed output (large
unexplained diffs, results without a run, tests that do not run) will get change requests or be closed.

## Reporting issues

[Open an issue](https://github.com/FarukValjevac/Harness-Lab/issues/new/choose) and pick a form:

- **Bug report**: the command, the model and provider, what happened and what you expected, and the trace if it helps
  (check it for private data first).
- **New practice task**: the goal, the acceptance criteria and what the hidden tests would check.

Security problems, such as a way out of the sandbox or the workspace, go through private reporting, not a public
issue: see [SECURITY.md](SECURITY.md).

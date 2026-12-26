# Contributing

Contributions are welcome. harness-lab asks how much each part of an agent harness helps a model do real work, from a
small free one to a strong one. Most contributions fall into a few groups: adding a hard task, running evals and adding
results, adding or improving a part of the harness, improving the docs, or fixing a bug.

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
uv run pytest                  # all tests, a few minutes
```

CI runs the same commands on every pull request (without the Docker tests). You do not have to run them yourself before
pushing: while you work, `uv run pytest tests/test_<module>.py` is enough. If a check fails, its log says what to fix.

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
- A test that reads graders, solutions or other answers in `practice/` has to be in `NEED_ANSWERS` in
  `src/harness/improve_code.py`, because changes that a model makes to the code are checked without them.

## Practice tasks

There are two suites:

- `practice/easy/` is v1's 12 tasks on a small project. It is frozen, so that v2 can be compared with v1's results: a
  test fails when any file in it is changed, added or removed.
- `practice/hard/` is where new tasks go, on the larger project in `practice/hard/workspace/`, with a rulebook of its
  own. The project has its own environment: run its checks from its folder (`uv run ruff check`,
  `uv run ruff format --check`, `uv run mypy .`, `uv run pytest`). [DATA.md](DATA.md) says how all of it was made.

### Adding a hard task

A task needs no harness code. To propose only the idea, use the
[task form](https://github.com/FarukValjevac/Harness-Lab/issues/new?template=task.yml). To write it:

1. **Put the files into `runs/candidates/`**, which git ignores. All have the same id. `roman` (code) and
   `research-python` in `practice/easy/` show the format.
   - `tasks/<id>.toml`: `id`, `goal` and `acceptance`; `kind = "research"` for a research task.
   - `graders/<id>.py`: hidden pytest tests that the agent never sees. A long job lists its steps in its task file as
     `[[features]]`, and has a `graders/<id>.<step>.py` for each instead. A fresh session gets each of them, in this
     order, so a later step names what it needs of an earlier one. One solution is for the whole job.
   - `graders/<id>.toml`, for a research task: `facts`, for each fact a list of phrases in lowercase of which one is
     enough, and `reference`, a right answer for the judge, with a citation in every paragraph and at least two sources.
   - `solutions/<id>.toml`, for a code task: `[[edit]]` entries with `file`, `old` (in the file exactly once) and `new`.
     Without `old`, the text is added at the end, or the file is created.
   - `setups/<id>.toml`, if needed: edits made before the agent starts, such as a planted bug. The goal names every
     visible test that fails because of them, like `test_it`.
   - `origins/<id>.toml`: `kind` (`conventions`, `imports`, `distant-bug`, `missed-requirement`, `planted-instruction`,
     `long-job` or `research-conflict`) and `made`, how you made it.

   `uv run harness gen-tasks --kind K --seed N` lets a model write a candidate of the first five kinds there. It needs a
   strong model, with `max_tokens` high enough for a whole task (16,000 or more).
2. **Check it.** The acceptance criteria say what the graders check, without giving the tests away. The reference
   solution passes the hidden tests and the project's own checks, and the untouched project fails the hidden tests. The
   facts of a research task are stable and on a public page that you looked at.
3. **Calibrate it.** `uv run harness calibrate` runs the candidates without the harness on the worker's model, three
   times each, and admits those that it fails in most runs; a run that a limit or a crash ended does not count. Name a
   strong model as `[models.worker]` first: the default 3B model fails almost everything, which says nothing about a
   task. Give it enough `max_tokens`: a reply cut off counts as the model's last word. An admitted task is copied to
   `practice/hard/` and named in `splits.toml`, and DATA.md gets the outcome of every candidate. With `--split held-out`
   the answers go into `practice/hard/held-out/`. If you have no strong model, open the pull request with the files in
   `candidates/` and say so; the maintainer calibrates them before the merge.
4. **Run `uv run pytest tests/test_grading.py tests/test_evals.py`**, which check the tasks in `practice/hard/` and
   their splits.

### License of the practice data

Everything in `practice/` is licensed under [CC-BY-4.0](practice/LICENSE), the code outside it under [MIT](LICENSE). By
contributing a task you agree to publish it under CC-BY-4.0: anyone may use and change it, also commercially, if they
give credit (name "Faruk Valjevac, harness-lab"). So contribute only what was made for harness-lab and is yours to
license, nothing copied from other projects, courses or benchmarks, and say in the pull request how it was made (by
hand, or with which model and prompt) for [DATA.md](DATA.md).

## Adding a part

A part is a LangChain middleware that anybody can use in an agent of their own ([example](examples/drop_in.py)).

1. Write it in `src/harness/parts/<part>.py`, and export it in `parts/__init__.py`. It imports nothing from harness-lab
   outside `harness.parts`: what it needs, it gets as an argument. Test it in `tests/parts/test_<part>.py`.
2. Add its class name to `Part` in `src/harness/config.py`, and build it in `available` in `run_session`
   (`src/harness/agent.py`). Its place there is the order in which the parts run (`after_model` hooks run in reverse),
   so say in a comment why it is there if that matters.
3. Leave it off at first, as `Screener` is: take it out of `DEFAULT_PARTS`, next to `Part`, and name it in the test that
   lists the parts that are off.
4. Add a probe to `EFFECTS` in `tests/test_evals.py`: a short scripted session that shows the part's effect. The tests
   then check that the effect is there only while the part is in use.
5. Say what it does in [docs/HARNESS.md](docs/HARNESS.md).

Whether a part helps is a question for an eval with and without it, not for a guess. For that, use a copy of
`evals.toml` (`--configs`) with an entry whose `parts` names it too. If it helps, the maintainer switches it on in
`harness.toml`, which makes a new version in `versions/`, and adds an entry that drops it to `evals.toml`.

## Adding a recipe

A recipe is the text that tells the improver how to look for a better version: what to read, what to change and what to
leave alone. `harness improve` follows the newest one in `recipes/`, and proposes the next once a
change got its verdict.

- Write the whole recipe in a new file with the next number, such as `recipes/r002.md`, while no round is running. Do
  not edit an earlier one: the records in `results/rounds/` name the recipe that each round followed.
- Say what it is based on: the round or the failures that taught it. Give steps that a model can follow, not hopes.
- A recipe cannot loosen anything. What an improver may change is fixed by [`improve.toml`](improve.toml) and checked in
  code, whatever the recipe says, and only the maintainer edits that file.

## Eval results

Results are files in `results/`, written by `harness eval` and `harness study`. A pull request that adds results:

- adds the file that the command wrote, unedited, and names the model, provider, machine and the exact command;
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
- A review by one of the maintainer's agents is posted on the pull request before the merge, as a comment review that
  starts with "Automated review". It gives the findings and what was fixed, or says that nothing was found. It is not a
  review by the maintainer.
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

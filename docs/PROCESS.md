# Process

How work on harness-lab is planned, built and checked, by a person or a coding agent. `CONTRIBUTING.md` covers
setup and pull requests; this covers how the work itself is done.

## The checks

```sh
uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest
```

CI runs the same on every pull request, without the Docker tests.

## Planning

When asked to plan, write the plan to `docs/PLAN_<NAME>.md` and write no code.

- Split the work into phases, each building on the last and each leaving `main` green.
- Name the modules each phase adds or changes and what each holds, following `docs/CODE_STANDARDS.md`, so the
  structure is reviewed with the plan.
- Give each phase success criteria you can check yourself: tests that pass, commands and their output, and real
  runs where a number is claimed. Write each as a checkbox.
- Then stop until the plan is approved.

Larger work becomes a user story (`[US-NN]`) with sub-issues (`[US-NN-MM]`) on the project board.

## Building

For each issue: one branch (`<issue>-<slug>`), one pull request with `Closes #<issue>`. For each piece of work:

1. Build it, with tests.
2. Run the checks, and check every success criterion in the issue. Fix whatever fails.
3. Review the diff as a reviewer would, against `docs/CODE_STANDARDS.md`. Look for strings repeated across files,
   two ways of doing one thing, modules reaching into each other, framework features rebuilt by hand, and
   instructions written as scripts. Fix what you find. **Green checks are not a review.**
4. For a harness change, run the agent once on a practice task, not only the tests.
5. Tick off the criteria in the issue and the plan, and update the README if users can see the change.
6. Commit with a prefixed message (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `ci:`, `chore:`).

When a phase is done, review its whole diff the same way before starting the next.

## Rules

- Never lower a threshold, turn off a rule, skip a test or exclude a file to get a green run. If a rule looks wrong,
  stop and ask.
- Tests never call a model. Real runs happen only when an issue asks for one, with the models and limits the
  maintainer chooses.
- Results come only from real runs and are added unedited.
- Never push to `main`. The maintainer's agents squash-merge a pull request, the release one included, once it has been
  reviewed and every check on its newest commit is green. Never merge on a red or running check.
  Open the maintainer's own pull requests as a draft and mark them ready after the review is posted: a ready one
  merges by itself once CI is green.
- Before they merge, the maintainer's agents post their review on the pull request, as a comment review and not an
  approval. It starts with "Automated review" and gives the real findings and what was fixed, or says that nothing was
  found. It never reads as a review by the maintainer, never reports a review that did not happen, and leaves
  out the details of security problems that are private or not fixed yet.
- Never weaken the fence, the sandbox, the workspace limits or the web address checks without the maintainer's
  sign-off. A security problem goes through `SECURITY.md`, not a public issue.

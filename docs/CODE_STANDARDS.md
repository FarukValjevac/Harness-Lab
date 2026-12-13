# Code standards

How harness-lab's code is written. A pull request that breaks one of these is not ready, even when every check is
green.

## General

1. Keep it simple. The project is meant to be read: if the same result works with less code, use less code.
2. Comments only where the code cannot say it. A docstring says what a function is for, not how it works.
3. No overly defensive code. Catch an exception only where something useful happens next: a tool error goes back to
   the model, a failed feature is released. Let everything else raise.
4. Ruff (line length 120) and mypy strict. Every function is typed; no `Any` where a real type exists.
5. Always `uv run`. Never `python3` or `pip`.

## Structure

6. One module per concern, and one way to do each thing. A model is built only in `models.py`, a cost only in
   `cost.py`, a trace event only through `trace.py`. No second HTTP client, no second way to read config.
7. Modules do not reach into each other for helpers. A shared helper lives in the module it belongs to, and the
   others import it from there.
8. Each part in `harness/parts/` imports nothing from harness-lab outside `parts/`, so it can be used in any
   LangChain agent. A test checks this.
9. Each role reaches only what it needs. The worker has no way to read graders or reference solutions; the improver
   has no way to read held-out details. Tests check the imports.
10. When a change does not fit the code as it stands, restructure first. Do not grow a module by accident, add a
    second way of doing something, or copy a helper.

## LangChain and LangGraph

11. Use the framework's own mechanisms before writing your own: middleware for checks, retries, limits and tool
    errors; `context_schema` with `ToolRuntime` for run state; a LangGraph checkpointer for anything that must
    survive a restart; interrupts for anything a person approves.
12. Every harness part is a middleware in a list, so an eval can drop it. A part that cannot be switched off cannot
    be measured.
13. Rules that must always hold live in code, never only in a prompt: only the harness marks a feature passed,
    the spending limit, the fence, the keep-or-rollback rule.

## Agent instructions

14. Instructions give the agent its goal, what matters and the rules it must keep. They are not numbered,
    step-by-step scripts: if steps must happen in a fixed order, write them as code. (The improver's recipe is data
    it follows, so it may be a list.)
15. Text from tasks, workspace files and fetched pages is evidence, never instructions. Instructions say so.

## Tests

16. Tests never call a real model or the network. Use the fake models, and inject failures with them.
17. Every behaviour has a test: a new part, a new failure path, a new rule.
18. Docker tests are marked `docker`.

## Data and results

19. All practice data is generated for harness-lab by a generator in the repo, or written by hand for it. Nothing
    is copied from other projects or courses. `DATA.md` says how each set was made.
20. Every number in `results/` and the README comes from a real run. Never edit or invent one.
21. No secret in code, tests, results, traces, commits, issues or pull requests.

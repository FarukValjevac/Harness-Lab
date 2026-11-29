# harness-lab

A small, readable agent harness that makes free local models do real work, and measures how much each part of the harness helps.

> Agent = model + harness. This repository is about the harness.

Work in progress. See the [project board](https://github.com/users/FarukValjevac/projects/7) for the plan.

## Development

```sh
uv sync
uv run harness --help
uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest
```

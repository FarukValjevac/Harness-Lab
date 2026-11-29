# textkit

A small text utility library. Python 3.12, src layout, no third-party dependencies.

- `src/textkit/core.py`: pure text functions (no printing, no files)
- `src/textkit/cli.py`: command-line interface; uses `core`, never the other way round
- `tests/`: pytest, one file per module (`test_core.py`, `test_cli.py`)
- `docs/conventions.md`: how functions, errors and tests are written here (read it before adding code)

Every public function has type hints, a one-line docstring and tests.
Checks: `pytest -q`, `ruff check .`, `mypy .`

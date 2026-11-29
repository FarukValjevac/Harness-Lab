# Conventions

- Public functions live in `core.py`, have full type hints and a one-line docstring.
- Invalid input raises `ValueError` with a short message, e.g. `ValueError("width must be positive")`.
- No third-party dependencies; the standard library is enough.
- Tests go in `tests/test_core.py` (or `tests/test_cli.py` for the CLI): one test function per behaviour,
  named `test_<function>_<behaviour>`.
- Keep functions small. Prefer clear code over clever code.

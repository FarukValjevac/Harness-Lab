# Conventions

## Code

- Every function has type hints. A public class or function has a one-line docstring, unless its name says it all.
- A function that carries out a rule quotes the rule's number in its docstring or beside the line: `(R4.4)`.
- Dataclasses are frozen. A function returns a new value and never changes its arguments.
- Members are always handled in alphabetical order of their ids, so the order of the input never changes a result.
- Integers only. Round down with `//`. No `float`, no `Decimal`, no `/`, no `round()`.
- No reading of the current date or time: days come in as arguments.
- The standard library is enough. Hypothesis, for tests, is the only other package besides the checking tools.

## Errors

- Bad input raises `ValueError` where it is first seen, with a short message that starts in lowercase and names the
  member or day: `ValueError("bo: no readings on 2026-03-04")`.
- No other exception type is defined. The command line prints the message as one line and exits with 1.

## Output

- Only `report` turns money or energy into text: money as `12.05`, energy as `1.050 kWh`.
- A credit is negative on a bill. In `tariff` every price is positive; `billing` gives it its sign.

## Tests

- One file per module, `tests/test_<module>.py`. Properties that must hold for any input are in
  `tests/test_properties.py` and use Hypothesis.
- One test per behaviour, named after it. It quotes the rule it covers: `"""R5.6"""` as docstring.
- `tests/samples.py` builds members, readings and quiet months. A test states only the readings it is about.

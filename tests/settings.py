"""The checkout's `improve.toml` with fixed numbers, because a person sets the numbers to their own models."""

from pathlib import Path

NUMBERS = """\
[objectives]
pass_rate = 0.60
judge_score = 2.0

[noise]
pass_rate = 0.05
judge_score = 0.2
dollars_per_task = 0.01
minutes_per_task = 0.5

[tolerance]
pass_rate = 0.02
judge_score = 0.1
dollars_per_task = 0.02
minutes_per_task = 1.0

[round]
spending_limit_usd = 5.00
workers = 3
allowed_models = ["worker", "reviewer"]

"""
_FILE = (Path(__file__).parent.parent / "improve.toml").read_text()
IMPROVE = NUMBERS + _FILE[_FILE.index("[fence]") :]

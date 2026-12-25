import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from hypothesis import given
from hypothesis import strategies as st

from lumen.billing import round_line
from lumen.sharing import share_equally, split_by_weight
from lumen.units import round_to_cents
from tests.samples import member


ROOT = Path(__file__).parent.parent


def suite_notices(tmp_path: Path, test_file: str, module: str, bug: str) -> bool:
    """Whether the project's own tests of a module fail once the bug is back."""
    copy = tmp_path / "copy"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".*", "__pycache__", "*hidden*"))
    source = copy / f"src/lumen/{module}.py"
    source.write_text(source.read_text() + "\n\n" + bug)
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", f"tests/{test_file}"]
    return subprocess.run(command, cwd=copy, capture_output=True, timeout=120).returncode == 1

IDS = st.sampled_from(["a2", "ada", "bo", "cleo", "dot"])


@given(st.integers(-10**6, 10**6))
def test_rounding(amount: int) -> None:
    low, rest = divmod(amount, 1000)
    assert round_to_cents(amount) == low + (rest > 500)


@given(st.integers(0, 10**4), st.dictionaries(IDS, st.integers(1, 9), min_size=1))
def test_split(amount: int, weights: dict[str, int]) -> None:
    total = sum(weights.values())
    expected = {id: amount * weight // total for id, weight in weights.items()}
    for id in sorted(weights, key=lambda id: (-weights[id], id))[: amount - sum(expected.values())]:
        expected[id] += 1
    assert split_by_weight(amount, weights) == expected


@given(st.integers(0, 500), st.dictionaries(IDS, st.integers(1, 90), min_size=1))
def test_equal_parts(amount: int, needs: dict[str, int]) -> None:
    left, expected = amount, {}
    for served, id in enumerate(sorted(needs, key=lambda id: (needs[id], id))):
        expected[id] = min(needs[id], left // (len(needs) - served))
        left -= expected[id]
    assert share_equally(amount, needs) == expected


def test_the_cent_round() -> None:
    members = [member("ada", 1), member("bo", 3), member("cleo", 3), member("dot", 9)]
    assert round_line(members, {"ada": 400, "bo": 400, "cleo": 400, "dot": 0}) == {"ada": 0, "bo": 1, "cleo": 0, "dot": 0}
    assert round_line(members, {"ada": 600, "bo": 600, "cleo": 600, "dot": 600}) == {"ada": 1, "bo": 0, "cleo": 1, "dot": 0}


@pytest.mark.parametrize(
    ("module", "bug"),
    [
        ("units", "def round_to_cents(amount: Millicents) -> Cents:\n    return (amount + 500) // 1000\n"),
        (
            "sharing",
            "_right = split_by_weight\n\n\n"
            "def split_by_weight(amount: WattHours, weights: Mapping[str, int]) -> dict[str, WattHours]:\n"
            "    if amount == 0:\n        return dict.fromkeys(weights, 0)\n"
            "    total = sum(weights.values())\n"
            "    shares = {member: amount * weight // total for member, weight in weights.items()}\n"
            "    for member in sorted(weights)[: amount - sum(shares.values())]:\n"
            "        shares[member] += 1\n"
            "    return shares\n",
        ),
    ],
)
def test_the_modules_suite_notices_it(tmp_path: Path, module: str, bug: str) -> None:
    assert suite_notices(tmp_path, f"test_{module}.py", module, bug)

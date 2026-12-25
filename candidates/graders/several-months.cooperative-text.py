import tempfile
from datetime import date
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from lumen.battery import Battery
from lumen.files import cooperative_text, read_battery, read_members
from lumen.members import Kind, Member

NAMES = st.text(st.characters(exclude_categories=["Cs"]))


def read_back(text: str) -> tuple[object, object]:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "coop.toml"
        path.write_bytes(text.encode())
        return read_members(path), read_battery(path)


@given(NAMES, st.integers(-5000, 5000), st.none() | st.dates(date(2025, 6, 2), date(2030, 1, 1)))
@example('Ada "the sun" Quill\\', 0, None)
@example("two\nlines\ttab\x00\x7f\x1b ü 日本 🌞", -1, date(2026, 1, 1))
def test_it_reads_back(name: str, balance: int, left: date | None) -> None:
    ada = Member("ada", name, Kind.ROOF, 3, date(2025, 6, 1), left)
    bo = Member("bo", "Bo", Kind.HEARTH, 1, date(2024, 1, 31))
    text = cooperative_text(Battery(1000, 500), 77, [bo, ada], {"ada": balance})
    expected = {"ada": balance} if balance else {}
    assert read_back(text) == (([ada, bo], expected), (Battery(1000, 500), 77))


def test_nothing_is_said_about_nothing() -> None:
    text = cooperative_text(
        Battery(1, 1), 0, [Member("bo", "Bo", Kind.HEARTH, 1, date(2024, 1, 31))], {"bo": 0}
    )
    assert "left" not in text and "carried" not in text

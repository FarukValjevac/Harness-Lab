import tomllib
from datetime import date
from pathlib import Path

from lumen.battery import Battery
from lumen.files import read_battery, read_members
from lumen.members import Kind, Member

DATA = Path(__file__).parent.parent / "data"
OLD, APRIL = date(2025, 6, 1), date(2026, 4, 1)


def test_the_members() -> None:
    members, balances = read_members(DATA / "cooperative.toml")
    assert sorted(members, key=lambda member: member.id) == [
        Member("ada", "Ada Quill", Kind.ROOF, 3, OLD),
        Member("bo", "Bo Fenn", Kind.HEARTH, 1, OLD),
        Member("gil", "Gil Tarn", Kind.HEARTH, 2, APRIL),
        Member("hana", "Hana Voss", Kind.ROOF, 4, date(2026, 4, 15)),
        Member("june", "June Pell", Kind.HEARTH, 1, date(2026, 4, 2)),
    ]
    assert {member: cents for member, cents in balances.items() if cents} == {
        "ada": -120,
        "bo": 340,
    }


def test_the_battery() -> None:
    assert read_battery(DATA / "cooperative.toml") == (Battery(10_000, 1_500), 500)
    assert set(tomllib.loads((DATA / "cooperative.toml").read_text())) == {"battery", "members"}


def test_the_refused() -> None:
    assert (DATA / "refused.txt").read_text().split() == ["ivo", "R2.2"]

from datetime import date
from pathlib import Path

from lumen.battery import Battery
from lumen.files import read_battery, read_members
from lumen.members import Kind, Member

DATA = Path(__file__).parent.parent / "data"
OLD = date(2025, 6, 1)


def test_the_members() -> None:
    members, balances = read_members(DATA / "cooperative.toml")
    assert sorted(members, key=lambda member: member.id) == [
        Member("ada", "Ada Quill", Kind.ROOF, 3, OLD),
        Member("bo", "Bo Fenn", Kind.HEARTH, 2, OLD),
        Member("cleo", "Cleo Marsh", Kind.ROOF, 4, OLD),
        Member("dot", "Dot Winter", Kind.HEARTH, 2, OLD),
        Member("eli", "Eli Row", Kind.ROOF, 6, OLD, date(2026, 4, 30)),
    ]
    assert {member: cents for member, cents in balances.items() if cents} == {"ada": -120, "bo": 340, "dot": 45}


def test_the_battery() -> None:
    assert read_battery(DATA / "cooperative.toml") == (Battery(10_000, 1_500), 500)


def test_the_refused() -> None:
    assert (DATA / "refused.txt").read_text().split() == ["bo", "cleo", "dot"]

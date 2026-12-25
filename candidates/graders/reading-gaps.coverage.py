from datetime import date

from lumen.clock import Month
from lumen.metering import Coverage, MeterBook, Reading
from tests.samples import at, member


def test_only_active_days_count() -> None:
    ada = member("ada", joined=date(2026, 3, 27), left=date(2026, 3, 30))
    read = [(27, 0), (28, 0), (28, 95), (29, 3), (31, 5)]
    book = MeterBook(
        [ada], [Reading("ada", at(date(2026, 3, day), slot), 0, 5) for day, slot in read]
    )
    assert book.coverage(ada, Month(2026, 3)) == Coverage(slots=96 + 92 + 96, filled=94 + 91 + 96)
    assert book.coverage(ada, Month(2026, 4)) == Coverage(slots=0, filled=0)


def test_a_month_with_a_long_day() -> None:
    book = MeterBook([member("ada")], [])
    assert book.coverage(member("ada"), Month(2026, 10)) == Coverage(slots=2980, filled=2980)

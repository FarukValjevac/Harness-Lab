from lumen.account import Account
from lumen.billing import Line
from lumen.clock import Month
from lumen.report import account_text
from tests.samples import member


def test_account() -> None:
    lines = {line: 100 * number - 305 for number, line in enumerate(Line)}
    ada = Account(
        member=member("ada"),
        first=Month(2026, 3),
        last=Month(2026, 5),
        start=-1,
        lines=lines,
        due=1205,
        end=7,
    )
    assert account_text(ada).splitlines()[:11] == [
        "Ada (ada), 2026-03 to 2026-05",
        "----------------------------------------",
        "carried at the start               -0.01",
        "pool taken                         -3.05",
        "battery taken                      -2.05",
        "grid bought                        -1.05",
        "losses                             -0.05",
        "pool given                          0.95",
        "battery given                       1.95",
        "grid sold                           2.95",
        "fee                                 3.95",
    ]
    assert account_text(ada).splitlines()[-3:] == [
        "----------------------------------------",
        "due                                12.05",
        "carried at the end                  0.07",
    ]

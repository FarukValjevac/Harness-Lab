import pytest
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from scripted import ScriptedModel, say

from harness.parts import CitationGuard
from harness.parts.citations import check_citations, clean_url
from harness.tools.web import Page, PageCache

ADA = "https://en.wikipedia.org/wiki/Ada_Lovelace"
BABBAGE = "https://example.org/babbage"


def cache() -> PageCache:
    c = PageCache()
    c.add(Page(ADA, "Ada Lovelace", "She is often regarded as the first computer programmer. Born in 1815."))
    c.add(Page(BABBAGE, "Babbage", "Charles Babbage designed the Analytical Engine."))
    return c


GOOD = f"""Ada Lovelace is "often regarded as the first computer programmer" [1].

She wrote about the Analytical Engine, designed by Babbage [2][1].

Sources:
[1] {ADA}
[2] Babbage biography — {BABBAGE}
"""


def problems(answer: str) -> list[str]:
    return check_citations(answer, cache().texts()).report.splitlines()


def test_a_well_sourced_answer_passes() -> None:
    assert check_citations(GOOD, cache().texts()).ok


def test_uncited_paragraph() -> None:
    answer = GOOD.replace("designed by Babbage [2][1].", "designed by Babbage.")
    assert problems(answer) == [
        "Paragraph 2 has no citation: 'She wrote about the Analytical Engine, designed by Babbage.'"
    ]


def test_unknown_and_unfetched_sources() -> None:
    answer = GOOD.replace("[2][1]", "[3]").replace(BABBAGE, "https://example.org/never-read")
    assert problems(answer) == [
        "Source [2] (https://example.org/never-read) was never fetched in this run. Fetch it or remove it.",
        "Paragraph 2 cites [3], which is not in the sources list.",
    ]


def test_invented_quote() -> None:
    answer = GOOD.replace("often regarded as the first computer programmer", "the very first programmer in history")
    assert problems(answer)[0].startswith('Quote "the very first programmer in history" does not appear')


def test_a_quote_may_end_with_the_punctuation_of_the_answer() -> None:
    assert problems(GOOD.replace("first computer programmer", "first computer programmer,")) == []


def test_a_quote_may_join_a_word_that_the_page_breaks_at_the_end_of_a_line() -> None:
    page = "This document thus defines text/javascript and text/\n   ecmascript but marks them as obsolete."
    answer = 'It "thus defines text/javascript and text/ecmascript" [1].\n\nSources:\n[1] https://example.org/rfc'
    assert check_citations(answer, {"https://example.org/rfc": page}).ok


@pytest.mark.parametrize(
    ("quote", "ok"),
    [
        ("thus defines text/javascript and text/ecmascript but marks", True),
        ("and text/ecmascript but marks them", True),
        ("thus defines text/javascript or text/ecmascript but marks", False),
        ("thus defines text/typescript and text/ecmascript but marks", False),
        ("thus definestext/javascript and text/ecmascript but marks", False),
        ("thus defines text/java script and text/ecmascript", False),
    ],
)
def test_only_a_line_break_of_the_page_joins_two_words(quote: str, ok: bool) -> None:
    page = "This document thus defines text/javascript\nand text/\n   ecmascript but\n\nmarks them as obsolete."
    answer = f'It "{quote}" [1].\n\nSources:\n[1] https://example.org/rfc'
    assert check_citations(answer, {"https://example.org/rfc": page}).ok is ok


@pytest.mark.parametrize(
    ("page_marks", "quote", "ok"),
    [
        ('""', "made using 'Implicit TLS' (as defined below), in preference to", True),
        ('""', "made using \u2018Implicit TLS\u2019 (as defined below), in preference to", True),
        ("\u201c\u201d", "made using 'Implicit TLS' (as defined below), in preference to", True),
        ("\u201c\u201d", "made using \u2018Implicit TLS\u2019 (as defined below), in preference to", True),
        ('""', "made using 'Explicit TLS' (as defined below), in preference to", False),
        ('""', "made using Implicit TLS (as defined below), in preference to", False),
        ('""', "made using 'Implicit TLS' as defined below, in preference to", False),
    ],
)
def test_quotation_marks_inside_a_quote_may_be_of_another_kind(page_marks: str, quote: str, ok: bool) -> None:
    page = f"They are made using {page_marks[0]}Implicit TLS{page_marks[1]} (as defined below), in preference to 25."
    answer = f'They are "{quote}" [1].\n\nSources:\n[1] https://example.org/rfc'
    assert check_citations(answer, {"https://example.org/rfc": page}).ok is ok


NOTE = """
   |  *Note:* An earlier version of this specification recommended a
   |  maximum of five redirections ([RFC2068], Section 10.3).  Content
   |  developers need to be aware of this.
   |
   |  Some clients accept a | b
   || c as a value.
"""


@pytest.mark.parametrize(
    ("quote", "ok"),
    [
        ("An earlier version of this specification recommended a maximum of five redirections", True),
        ("An earlier version of this specification recommended a maximum of ten redirections", False),
        ("this specification recommended a | maximum of five redirections", True),  # copied with its bar
        ("need to be aware of this. Some clients accept", True),  # over a line with only a bar
        ("Some clients accept a b", False),  # a bar inside a line
        ("accept a | b c as a value", False),  # not a bar of the margin
    ],
)
def test_a_bar_in_front_of_a_line_of_the_page_does_not_count(quote: str, ok: bool) -> None:
    answer = f'It says "{quote}" [1].\n\nSources:\n[1] {ADA}\n'
    assert check_citations(answer, {ADA: NOTE}).ok is ok


@pytest.mark.parametrize(
    ("page", "quote", "ok"),
    [
        ('Use a 6" wide pipe for it.', "Use a 6' wide pipe", False),
        ('It is 6 " wide and 8 " tall.', "6 ' wide and 8 ' tall", False),
        ('A 6" pipe and an 8" pipe both fit.', "A 6' pipe and an 8' pipe", False),
        ('Use a "wide" 6" pipe for it.', "Use a 'wide' 6' pipe", False),
        ("Use a 6' wide pipe for it.", "Use a 6\u2019 wide pipe", True),
        ('They are made using "Implicit\n   TLS" as defined below.', "made using 'Implicit TLS' as defined", True),
        ('They are made using "Implicit TLS" as defined below.', "are made using 'Implicit", True),  # ends in the pair
        ("They are made using \u201cImplicit TLS\u201d here.", "are made using \u201cImplicit TLS", True),
    ],
)
def test_only_a_pair_of_double_marks_counts_as_single_ones(page: str, quote: str, ok: bool) -> None:
    answer = f'It says "{quote}" [1].\n\nSources:\n[1] {ADA}\n'
    assert check_citations(answer, {ADA: page}).ok is ok


@pytest.mark.parametrize(
    ("page", "ok"),
    [
        ("Run this:\n\n   cat access.log\n   | grep error to see", False),  # a pipe of the shell
        ("| cat access.log\n| grep error to see\nthe errors", False),
        ("| cat access.log\n| grep error to see", True),  # a note at the start of the page
        ("Run this:\n \n| cat access.log\n| grep error to see\n\nDone.", True),
    ],
)
def test_only_a_block_of_lines_with_bars_has_a_margin(page: str, ok: bool) -> None:
    answer = f'It says "cat access.log grep error to see" [1].\n\nSources:\n[1] {ADA}\n'
    assert check_citations(answer, {ADA: page}).ok is ok


def test_missing_sources_section() -> None:
    assert "no 'Sources:' section" in problems("Ada was a programmer [1].")[0]


def test_urls_keep_balanced_brackets() -> None:
    assert clean_url("https://en.wikipedia.org/wiki/Python_(programming_language)") == (
        "https://en.wikipedia.org/wiki/Python_(programming_language)"
    )
    assert clean_url("https://example.org/a).") == "https://example.org/a"
    assert clean_url("https://example.org/a),") == "https://example.org/a"


def test_the_guard_sends_an_answer_back_until_its_citations_hold() -> None:
    pages: dict[str, str] = {}

    def fetched() -> dict[str, str]:
        """Two pages arrive after the first answer."""
        seen = dict(pages)
        pages.update(cache().texts())
        return seen

    model = ScriptedModel([say("Ada was a programmer."), say("Ada was a programmer [1]."), say(GOOD)])
    result = create_agent(model, middleware=[CitationGuard(fetched)]).invoke({"messages": [HumanMessage("go")]})
    assert result["messages"][-1].text == GOOD
    assert "you have not read any source yet" in model.calls[1][-1]["content"]
    assert model.calls[2][-1]["content"].startswith(
        "Your answer is not ready: the citation check failed.\n\nThe answer"
    )


def test_pages_match_with_or_without_a_fragment() -> None:
    pages = {f"{ADA}/#Life": "She is often regarded as the first computer programmer.", BABBAGE: "An engine."}
    assert check_citations(GOOD, pages).ok

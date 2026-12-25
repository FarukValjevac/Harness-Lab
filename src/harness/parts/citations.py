"""Citation checks for research answers: every claim cited, every source fetched, every quote real.

Expected answer format:

    Ada Lovelace published the first algorithm for a machine [1]. She called it "the science of operations" [2].

    Sources:
    [1] https://en.wikipedia.org/wiki/Ada_Lovelace
    [2] https://example.org/ada
"""

import re
from collections.abc import Callable, Mapping
from itertools import groupby
from typing import Any

from harness.parts.answer_gate import AnswerGate, GateState
from harness.parts.check_gate import CheckResult, first_lines, report_checks

FORMAT_HELP = "End the answer with a 'Sources:' section listing each source as '[n] URL'."
SOURCES_HEADING = re.compile(r"^\s*(?:#+\s*)?sources\s*:?\s*$", re.IGNORECASE | re.MULTILINE)
SOURCE_LINE = re.compile(r"^\s*\[(\d+)\][^\n]*?(https?://\S+)", re.MULTILINE)
CITATION = re.compile(r"\[(\d+)\]")
QUOTE = re.compile('["\u201c]([^"\u201d]+)["\u201d]')
MIN_QUOTE_WORDS = 4
MARGIN_BAR = re.compile(r"^\|(?:\s|$)", re.MULTILINE)

# a quote inside a quote changes its marks: "Implicit TLS" becomes 'Implicit TLS', but 6" stays apart from 6'
DOUBLE_MARKS = re.compile('(?<!\\w)["\u201c](?=\\S)([^"\u201c\u201d]+)(?<=\\S)["\u201d](?!\\w)')
OPENING_MARK = re.compile("(?<!\\w)\u201c(?=\\w)")  # alone too: a quote may end before the closing one
SINGLE_MARKS = str.maketrans("\u2018\u2019", "''")
NOTHING_FETCHED = (
    "Your answer is not ready: you have not read any source yet, so nothing can be cited.\n"
    "1. Call search_wikipedia with the topic.\n"
    "2. Call fetch_page with the most relevant URL from the results.\n"
    "3. Answer using only what the page says, cite it like [1], and end with:\n"
    "Sources:\n[1] <the URL you fetched>"
)


def clean_url(url: str) -> str:
    """Strip punctuation that ends a sentence, but keep balanced brackets: Python_(programming_language)."""
    url = url.rstrip(".,;:")
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1].rstrip(".,;:")
    return url


def normalize_url(url: str) -> str:
    """The same page has the same address, with or without a fragment or a slash at the end."""
    return url.strip().split("#", 1)[0].rstrip("/")


def normalize(text: str) -> str:
    text = OPENING_MARK.sub("'", text).translate(SINGLE_MARKS)
    return re.sub(r"\s+", " ", text).strip().lower()


def normalize_page(text: str) -> tuple[str, str]:
    """Like `normalize`, but the lines stay apart: the page as it is, and without the bar that newer RFCs put in front
    of each line of a note. Only a block between blank lines with a bar on every line is one: in a command, a line
    that starts with a bar goes on with a pipe."""
    blocks, without_bars = [], []
    for has_text, lines in groupby(text.splitlines(), key=lambda line: bool(line.strip())):
        if not has_text:
            continue
        block = DOUBLE_MARKS.sub(r"'\1'", "\n".join(lines))
        lines_of_block = [normalize(line) for line in block.splitlines()]
        blocks.append("\n".join(lines_of_block))
        is_note = all(line.startswith("|") for line in lines_of_block)
        without_bars.append(MARGIN_BAR.sub("", blocks[-1]) if is_note else blocks[-1])
    return "\n".join(blocks), "\n".join(without_bars)


def is_quoted(quote: str, page: tuple[str, str]) -> bool:
    """Whether the quote is in the page (see `normalize_page`). A line break counts as a space or as nothing: old
    documents break a line inside "text/javascript" too, and nobody would quote it so."""
    # "like this," has a comma that belongs to the answer's own sentence
    words = normalize(quote).rstrip(".,;:!? ").split(" ")
    pattern = re.compile("[ \n]".join("\n?".join(map(re.escape, word)) for word in words))
    return any(pattern.search(text) for text in page)


def check_citations(answer: str, pages: Mapping[str, str]) -> CheckResult:
    """Check an answer against the text of the fetched pages, by URL."""
    texts = {normalize_url(url): text for url, text in pages.items()}
    match = SOURCES_HEADING.search(answer)
    if not match:
        return CheckResult("citations", False, f"The answer has no 'Sources:' section. {FORMAT_HELP}")
    body, sources_text = answer[: match.start()], answer[match.end() :]
    sources = {int(n): clean_url(url) for n, url in SOURCE_LINE.findall(sources_text)}
    if not sources:
        return CheckResult("citations", False, f"The 'Sources:' section lists no sources. {FORMAT_HELP}")

    problems: list[str] = []
    for n, url in sorted(sources.items()):
        if normalize_url(url) not in texts:
            problems.append(f"Source [{n}] ({url}) was never fetched in this run. Fetch it or remove it.")

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip() and not p.strip().startswith("#")]
    if not paragraphs:
        problems.append("The answer has no text before the sources.")
    for i, paragraph in enumerate(paragraphs, 1):
        cited = [int(n) for n in CITATION.findall(paragraph)]
        preview = paragraph[:80] + ("…" if len(paragraph) > 80 else "")
        if not cited:
            problems.append(f"Paragraph {i} has no citation: '{preview}'")
            continue
        for n in cited:
            if n not in sources:
                problems.append(f"Paragraph {i} cites [{n}], which is not in the sources list.")
        cited_urls = [normalize_url(sources[n]) for n in cited if n in sources]
        cited_texts = [normalize_page(texts[url]) for url in cited_urls if url in texts]
        for quote in QUOTE.findall(paragraph):
            if len(quote.split()) < MIN_QUOTE_WORDS or not cited_texts:
                continue
            if not any(is_quoted(quote, text) for text in cited_texts):
                problems.append(f'Quote "{quote}" does not appear in the cited source; copy it exactly or rephrase.')
    return CheckResult("citations", not problems, first_lines("\n".join(problems)))


class CitationGuard(AnswerGate[GateState]):
    """The agent may only finish with an answer whose citations hold.

    `pages` returns what the agent has read so far: the text of each fetched page, by URL.
    """

    def __init__(self, pages: Callable[[], Mapping[str, str]]) -> None:
        super().__init__()
        self.pages = pages

    def judge(self, answer: str, state: GateState) -> dict[str, Any] | None:
        pages = self.pages()
        if not pages:  # the most common failure of small models: answering from memory
            report_checks([CheckResult("citations", False, "no page was fetched")])
            return {"last_feedback": NOTHING_FETCHED}
        result = check_citations(answer, pages)
        report_checks([result])
        if result.ok:
            return None
        feedback = (
            f"Your answer is not ready: the citation check failed.\n\n{result.report}\n\nFix it and answer again."
        )
        return {"last_feedback": feedback}

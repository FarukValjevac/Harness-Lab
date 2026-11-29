"""Citation checks for research answers: every claim cited, every source fetched, every quote real.

Expected answer format:

    Ada Lovelace published the first algorithm for a machine [1]. She called it "the science of operations" [2].

    Sources:
    [1] https://en.wikipedia.org/wiki/Ada_Lovelace
    [2] https://example.org/ada
"""

import re
from collections.abc import Callable

from harness.checks import CheckResult, first_lines
from harness.tools.web import PageCache

SOURCES_HEADING = re.compile(r"^\s*(?:#+\s*)?sources\s*:?\s*$", re.IGNORECASE | re.MULTILINE)
SOURCE_LINE = re.compile(r"^\s*\[(\d+)\][^\n]*?(https?://\S+)", re.MULTILINE)
CITATION = re.compile(r"\[(\d+)\]")
QUOTE = re.compile('["\u201c]([^"\u201d]+)["\u201d]')
MIN_QUOTE_WORDS = 4

CURLY = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
NOTHING_FETCHED = (
    "Your answer is not ready: you have not read any source yet, so nothing can be cited.\n"
    "1. Call search_wikipedia with the topic.\n"
    "2. Call fetch_page with the most relevant URL from the results.\n"
    "3. Answer using only what the page says, cite it like [1], and end with:\n"
    "Sources:\n[1] <the URL you fetched>"
)
FORMAT_HELP = "End the answer with a 'Sources:' section listing each source as '[n] URL'."


def clean_url(url: str) -> str:
    """Strip punctuation that ends a sentence, but keep balanced brackets: Python_(programming_language)."""
    url = url.rstrip(".,;:")
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1].rstrip(".,;:")
    return url


def normalize(text: str) -> str:
    text = text.translate(CURLY)
    return re.sub(r"\s+", " ", text).strip().lower()


def check_citations(answer: str, cache: PageCache) -> CheckResult:
    match = SOURCES_HEADING.search(answer)
    if not match:
        return CheckResult("citations", False, f"The answer has no 'Sources:' section. {FORMAT_HELP}")
    body, sources_text = answer[: match.start()], answer[match.end() :]
    sources = {int(n): clean_url(url) for n, url in SOURCE_LINE.findall(sources_text)}
    if not sources:
        return CheckResult("citations", False, f"The 'Sources:' section lists no sources. {FORMAT_HELP}")

    problems: list[str] = []
    for n, url in sorted(sources.items()):
        if cache.get(url) is None:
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
        pages = [page for n in cited if n in sources and (page := cache.get(sources[n])) is not None]
        for quote in QUOTE.findall(paragraph):
            if len(quote.split()) < MIN_QUOTE_WORDS or not pages:
                continue
            if not any(normalize(quote) in normalize(page.text) for page in pages):
                problems.append(f'Quote "{quote}" does not appear in the cited source; copy it exactly or rephrase.')
    return CheckResult("citations", not problems, first_lines("\n".join(problems)))


def citation_gate(
    cache: PageCache,
    on_result: Callable[[list[CheckResult]], None] = lambda _: None,
) -> Callable[[str], str | None]:
    def gate(answer: str) -> str | None:
        if not cache.pages:  # the most common failure of small models: answering from memory
            on_result([CheckResult("citations", False, "no page was fetched")])
            return NOTHING_FETCHED
        result = check_citations(answer, cache)
        on_result([result])
        if result.ok:
            return None
        return f"Your answer is not ready: the citation check failed.\n\n{result.report}\n\nFix it and answer again."

    return gate

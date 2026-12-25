"""Free research tools: search Wikipedia and read web pages. No paid search API.

Every page the agent reads is kept in a per-run cache, so citation checks can verify claims
against exactly the text the agent saw.
"""

import ipaddress
import re
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import unquote, urlparse

import httpx
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from harness.parts.citations import normalize_url
from harness.parts.tools import ToolError, make_tool

USER_AGENT = "harness-lab/0.1 (https://github.com/FarukValjevac/Harness-Lab)"
MAX_PAGE_BYTES = 2_000_000
MAX_REDIRECTS = 5
CHUNK_CHARS = 3_000
"""Small models have small context windows: pages are read in chunks."""
WIKI_API = "https://en.wikipedia.org/w/api.php"


@dataclass(frozen=True)
class Page:
    url: str
    title: str
    text: str


class PageCache:
    """Pages fetched during one run, by URL."""

    def __init__(self) -> None:
        self.pages: dict[str, Page] = {}

    def add(self, page: Page) -> None:
        self.pages[normalize_url(page.url)] = page

    def get(self, url: str) -> Page | None:
        return self.pages.get(normalize_url(url))

    def texts(self) -> dict[str, str]:
        return {url: page.text for url, page in self.pages.items()}


PAGE_FOOT = re.compile(r"\[Page \d+\]$")
PAGE_HEAD = re.compile(
    r"RFC \d+ .*\b(January|February|March|April|May|June|July|August|September|October|November|December) \d{4}$"
)
"""Number, title and date, as in "RFC 4329 Scripting Media Types April 2006"."""
SENTENCE_END = re.compile(r"[.!?][\"')\]\u201d]*$")


class _TextExtractor(HTMLParser):
    SKIP = frozenset({"script", "style", "noscript", "svg", "head", "nav", "footer", "form"})
    BLOCK = frozenset({"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr", "section", "article", "blockquote"})

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def join_printed_pages(text: str) -> str:
    """Without the foot of one printed page and the head of the next, which older RFCs have amid a sentence.

    Only a foot before such a head, or at the end of the text, is one: any other line may end in "[Page 4]" too.
    """
    lines: list[str] = []
    foot: int | None = None  # where in `lines` a foot is that nothing but blank lines has followed so far
    after_break = False
    for line in text.split("\n"):
        content = line.strip()
        if foot is not None and PAGE_HEAD.match(content):
            _cut_foot(lines, foot)
            foot, after_break = None, True
        elif content:
            if after_break:
                if lines and SENTENCE_END.search(lines[-1].rstrip()):
                    lines.append("")
                line, after_break = content, False
            foot = len(lines) if PAGE_FOOT.search(content) else None
            lines.append(line)
        elif not after_break:
            lines.append(line)
    if foot is not None:
        _cut_foot(lines, foot)
    return "\n".join(lines)


def _cut_foot(lines: list[str], foot: int) -> None:
    """Drop a page's foot, all after it and the blank lines before it."""
    del lines[foot:]
    while lines and not lines[-1].strip():
        lines.pop()


def html_to_text(html: str) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(html)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(parser.parts))
    text = re.sub(r"\n\s*\n+", "\n\n", join_printed_pages(text)).strip()
    return parser.title.strip(), text


def check_public_url(url: str) -> None:
    """Only public http(s) addresses: the agent must not reach this machine or the local network."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolError(f"only http and https URLs can be fetched, not '{url}'")
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror:
        raise ToolError(f"cannot resolve {parsed.hostname}") from None
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise ToolError(f"{parsed.hostname} is a local or private address and cannot be fetched")


def wikipedia_title(url: str) -> str | None:
    parsed = urlparse(url)
    if parsed.hostname == "en.wikipedia.org" and parsed.path.startswith("/wiki/"):
        return unquote(parsed.path.removeprefix("/wiki/")).replace("_", " ")
    return None


class FetchArgs(BaseModel):
    url: str = Field(description="The page URL (http or https)")
    start: int = Field(0, ge=0, description="Character offset to continue reading a long page")


class SearchArgs(BaseModel):
    query: str = Field(min_length=2, description="What to search for")


def web_tools(cache: PageCache, client: httpx.Client | None = None, check_url: bool = True) -> list[StructuredTool]:
    http = client or httpx.Client(timeout=20, headers={"User-Agent": USER_AGENT})

    def load(url: str) -> Page:
        if (cached := cache.get(url)) is not None:
            return cached
        if check_url:
            check_public_url(url)
        try:
            if title := wikipedia_title(url):
                page = _wikipedia_page(http, url, title)
            else:
                response = _get(http, url, check_url)
                response.raise_for_status()
                if len(response.content) > MAX_PAGE_BYTES:
                    raise ToolError(f"{url} is too large to read")
                page_title, text = html_to_text(response.text)
                page = Page(url, page_title or url, text)
        except httpx.HTTPError as exc:
            raise ToolError(f"could not fetch {url}: {exc}") from None
        cache.add(page)
        return page

    def fetch_page(url: str, start: int) -> str:
        page = load(url)
        chunk = page.text[start : start + CHUNK_CHARS]
        end = start + len(chunk)
        more = (
            f"\n… {len(page.text) - end} more characters: call again with start={end}" if end < len(page.text) else ""
        )
        return f"# {page.title}\n{page.url}\n\n{chunk}{more}"

    def search_wikipedia(query: str) -> str:
        params = {"action": "query", "list": "search", "srsearch": query, "srlimit": "5", "format": "json"}
        try:
            response = http.get(WIKI_API, params=params)
            response.raise_for_status()
            results = response.json()["query"]["search"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ToolError(f"Wikipedia search failed: {exc}") from None
        if not results:
            return "no results"
        lines = []
        for r in results:
            snippet = re.sub(r"<[^>]+>", "", r.get("snippet", ""))
            url = "https://en.wikipedia.org/wiki/" + r["title"].replace(" ", "_")
            lines.append(f"- {r['title']} — {url}\n  {snippet}")
        return "\n".join(lines)

    return [
        make_tool(
            "search_wikipedia",
            "Search English Wikipedia; returns titles, URLs and snippets.",
            SearchArgs,
            search_wikipedia,
        ),
        make_tool(
            "fetch_page",
            "Read a web page as text, in chunks. Only pages you fetched may be cited.",
            FetchArgs,
            fetch_page,
        ),
    ]


def _get(http: httpx.Client, url: str, check_url: bool) -> httpx.Response:
    """Follow redirects one hop at a time, so every address is checked before it is fetched."""
    for _ in range(MAX_REDIRECTS + 1):
        response = http.get(url, follow_redirects=False)
        if not response.is_redirect:
            return response
        url = str(response.url.join(response.headers["location"]))
        if check_url:
            check_public_url(url)
    raise ToolError(f"more than {MAX_REDIRECTS} redirects")


def _wikipedia_page(http: httpx.Client, url: str, title: str) -> Page:
    """Wikipedia's API returns clean plain text: far fewer tokens than the HTML page."""
    params = {
        "action": "query",
        "prop": "extracts",
        "explaintext": "1",
        "redirects": "1",
        "titles": title,
        "format": "json",
    }
    response = http.get(WIKI_API, params=params)
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", {})
    page: dict[str, str] = next(iter(pages.values()), {})
    if "extract" not in page:
        raise ToolError(f"no Wikipedia article for '{title}'")
    return Page(url, page.get("title", title), page["extract"])

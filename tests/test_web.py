import socket
import time
from typing import Any

import httpx
import pytest
from conftest import call_tool

from harness.parts.tools import ToolError
from harness.tools.web import CHUNK_CHARS, PageCache, check_public_url, html_to_text, web_tools

ARTICLE = """<html><head><title>Ada Lovelace</title><style>p{}</style></head>
<body><nav>Menu</nav><h1>Ada Lovelace</h1><p>Ada wrote   the first program.</p>
<script>alert(1)</script><p>She worked with Babbage.</p></body></html>"""


def handler(request: httpx.Request) -> httpx.Response:
    params = dict(request.url.params)
    if request.url.host == "en.wikipedia.org" and params.get("list") == "search":
        hits = [{"title": "Ada Lovelace", "snippet": "first <span>computer</span> programmer"}]
        return httpx.Response(200, json={"query": {"search": hits}})
    if request.url.host == "en.wikipedia.org" and params.get("prop") == "extracts":
        page = {"title": params["titles"], "extract": "Ada Lovelace was an English mathematician. " * 200}
        return httpx.Response(200, json={"query": {"pages": {"1": page}}})
    if request.url.host == "example.org":
        return httpx.Response(200, text=ARTICLE)
    return httpx.Response(404)


def run(cache: PageCache, name: str, **args: Any) -> str:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return call_tool(web_tools(cache, client, check_url=False), name, **args)


def test_html_to_text_keeps_content_only() -> None:
    title, text = html_to_text(ARTICLE)
    assert title == "Ada Lovelace"
    assert text == "Ada Lovelace\n\nAda wrote the first program.\n\nShe worked with Babbage."


def test_a_sentence_goes_on_over_a_printed_page_break() -> None:
    foot, head = "Doe        Informational        [Page 3]", "RFC 4329    Scripting Media Types    April 2006"
    page = f"   It marks them\n\n\n\n{foot}\n\x0c\n{head}\n\n\n   as obsolete.\n\n   See [Page 4]."
    assert html_to_text(page)[1] == "It marks them\nas obsolete.\n\n See [Page 4]."


def test_two_paragraphs_stay_apart_over_a_printed_page_break() -> None:
    page = "The first ends here.\n\nDoe  [Page 3]\n\x0c\nRFC 4329   Media Types   April 2006\n\nThe second."
    assert html_to_text(page)[1] == "The first ends here.\n\nThe second."


@pytest.mark.parametrize("after", ["the document", "\n\nRFC 2119 is the one", "\n\nSee also [Page 5]\n\nthere"])
def test_a_line_that_ends_like_the_foot_of_a_page_stays(after: str) -> None:
    page = f"The words are used\n\nas described in [Page 4]\n{after}"
    assert html_to_text(page)[1] == page.replace("\n\n\n", "\n\n")


def test_only_the_foot_before_the_next_page_is_dropped() -> None:
    page = "As described in [Page 4]\n\nDoe  [Page 3]\n\x0c\nRFC 4329   Media Types   April 2006\n\nof the document."
    assert html_to_text(page)[1] == "As described in [Page 4]\nof the document."


@pytest.mark.parametrize("page", ["Body as in [Page 4]", "The last words.\n\nDoe [Page 9]"])
def test_a_last_line_that_ends_like_the_foot_of_a_page_stays(page: str) -> None:
    assert html_to_text(page)[1] == page


@pytest.mark.parametrize("blank", ["\n", " \n", "\n[Page 1]\n", "\n[Page 1]\nRFC 1 A May 2006\n"])
def test_the_time_for_a_page_grows_with_its_length_only(blank: str) -> None:
    started = time.process_time()
    html_to_text("Text" + blank * 200_000 + "and more.")
    assert time.process_time() - started < 5  # well under a second; in quadratic time, minutes


def test_search_wikipedia() -> None:
    assert run(PageCache(), "search_wikipedia", query="first programmer") == (
        "- Ada Lovelace — https://en.wikipedia.org/wiki/Ada_Lovelace\n  first computer programmer"
    )


def test_fetch_caches_pages_and_reads_in_chunks() -> None:
    cache = PageCache()
    first = run(cache, "fetch_page", url="https://en.wikipedia.org/wiki/Ada_Lovelace")
    assert first.startswith("# Ada Lovelace\n") and f"call again with start={CHUNK_CHARS}" in first
    assert cache.get("https://en.wikipedia.org/wiki/Ada_Lovelace#Life") is not None
    assert "English mathematician" in run(
        cache, "fetch_page", url="https://en.wikipedia.org/wiki/Ada_Lovelace", start=CHUNK_CHARS
    )
    assert "Ada wrote the first program." in run(cache, "fetch_page", url="https://example.org/ada")


def test_fetch_errors_go_back_to_the_agent() -> None:
    assert run(PageCache(), "fetch_page", url="https://example.com/missing").startswith("error: could not fetch")


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://localhost:11434/api/tags",
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://[::1]/",
        "http://[fe80::1]/",
        "http://0.0.0.0/",
        "http://169.254.169.254/",
    ],
)
def test_local_and_non_http_urls_are_refused(url: str) -> None:
    with pytest.raises(ToolError, match=r"only http|local or private"):
        check_public_url(url)


def test_hostname_resolving_to_private_address_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_getaddrinfo(host: str, port: object) -> list[tuple[Any, ...]]:
        assert host == "internal.example"
        assert port is None
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(ToolError, match="local or private"):
        check_public_url("https://internal.example/secret")


def test_public_address_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_getaddrinfo(host: str, port: object) -> list[tuple[Any, ...]]:
        assert host == "example.org"
        assert port is None
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    check_public_url("https://example.org/page")


ADDRESSES = {"public.example": "93.184.216.34", "next.example": "93.184.216.35", "intranet.example": "10.0.0.5"}


def redirecting(request: httpx.Request) -> httpx.Response:
    hops = {
        "/to-local": "http://127.0.0.1:8080/admin",
        "/to-intranet": "http://intranet.example/",
        "/to-public": "https://next.example/ada",
        "/loop": "/loop",
    }
    if request.url.host in ("127.0.0.1", "intranet.example"):
        raise AssertionError(f"fetched {request.url}")
    if request.url.path in hops:
        return httpx.Response(302, headers={"location": hops[request.url.path]})
    return httpx.Response(200, text=ARTICLE)


def fetch_with_checks(monkeypatch: pytest.MonkeyPatch, url: str) -> str:
    def resolve(host: str, *_: Any) -> list[tuple[Any, ...]]:
        return [(None, None, None, "", (ADDRESSES.get(host, host), 0))]

    monkeypatch.setattr("socket.getaddrinfo", resolve)
    client = httpx.Client(transport=httpx.MockTransport(redirecting))
    return call_tool(web_tools(PageCache(), client), "fetch_page", url=url)


@pytest.mark.parametrize("path", ["/to-local", "/to-intranet"])
def test_redirects_to_local_addresses_are_refused(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    assert "local or private address" in fetch_with_checks(monkeypatch, f"https://public.example{path}")


def test_redirects_to_public_pages_are_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "Ada wrote the first program." in fetch_with_checks(monkeypatch, "https://public.example/to-public")


def test_redirect_chains_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "more than 5 redirects" in fetch_with_checks(monkeypatch, "https://public.example/loop")

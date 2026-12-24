from pathlib import Path
from typing import Any

import httpx
import pytest
from scripted import ScriptedModel, call, say

from harness.citations import check_citations
from harness.config import Config, HarnessConfig
from harness.guides import TaskSpec
from harness.job import Job
from harness.session import run_job, run_session
from harness.tools.files import Workspace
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
    return check_citations(answer, cache()).report.splitlines()


def test_a_well_sourced_answer_passes() -> None:
    assert check_citations(GOOD, cache()).ok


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


def test_missing_sources_section() -> None:
    assert "no 'Sources:' section" in problems("Ada was a programmer [1].")[0]


def handler(request: httpx.Request) -> httpx.Response:
    page = {"title": "Ada Lovelace", "extract": "She is often regarded as the first computer programmer."}
    return httpx.Response(200, json={"query": {"pages": {"1": page}}})


def test_research_job_is_gated_by_citations_and_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("socket.getaddrinfo", lambda *_: [(2, 1, 6, "", ("93.184.216.34", 0))])
    job = Job(tmp_path)
    job.start([TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])])
    model = ScriptedModel(
        [
            say("Ada was a programmer."),  # rejected: no sources
            call("fetch_page", url=ADA),
            say(f"Ada is often regarded as the first computer programmer [1].\n\nSources:\n[1] {ADA}"),
        ]
    )
    config = Config(harness=HarnessConfig(reviewer=False))
    client = httpx.Client(transport=httpx.MockTransport(handler))

    def session(*args: Any, **kwargs: Any) -> Any:
        return run_session(*args, **kwargs, web_client=client)

    summary = run_job(job, config, model, session=session)
    assert summary.passed == ["ada"]
    assert "you have not read any source yet" in model.calls[1][-1]["content"]
    saved = (tmp_path / "research" / "ada.md").read_text()
    assert saved.startswith("# Who was Ada Lovelace?") and "[1] https://en.wikipedia.org" in saved


def test_research_format_reaches_the_model_with_guides_off(tmp_path: Path) -> None:
    spec = TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])
    model = ScriptedModel([say("Ada was a programmer.")])
    config = Config(harness=HarnessConfig(guides=False, checks=[], reviewer=False))
    run_session(spec, Workspace(tmp_path), config, model)
    system, task = model.calls[0]
    assert "Sources:" not in system["content"]
    assert task["content"].count("'Sources:' section listing each source as '[n] URL'") == 1


def test_urls_keep_balanced_brackets() -> None:
    from harness.citations import clean_url

    assert clean_url("https://en.wikipedia.org/wiki/Python_(programming_language)") == (
        "https://en.wikipedia.org/wiki/Python_(programming_language)"
    )
    assert clean_url("https://example.org/a).") == "https://example.org/a"
    assert clean_url("https://example.org/a),") == "https://example.org/a"

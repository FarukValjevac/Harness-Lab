import json
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from scripted import ScriptedModel, say

from harness.agent import RunResult
from harness.cli import main
from harness.config import Config, HarnessConfig, SandboxConfig
from harness.evals import EvalConfig, EvalStopped, run_eval
from harness.grading import load_suite
from harness.langfuse import connect
from harness.parts.tools import SandboxError
from harness.tools.shell import LocalRunner
from harness.trace import Tracer, run_meta

SUITE = load_suite(Path(__file__).parent.parent / "practice/easy")
KEY = "lf-secret-0123456789"
META = run_meta(Config(), "v007")
Span = dict[str, Any]


class Server:
    """Langfuse, as far as the harness can tell."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answer: Callable[[], httpx.Response] = lambda: httpx.Response(200, json={})

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer()

    def spans(self) -> list[Span]:
        """Every span received, with its attributes as a dict."""
        bodies = [json.loads(request.content) for request in self.requests]
        spans = [s for body in bodies for s in body["resourceSpans"][0]["scopeSpans"][0]["spans"]]
        return [{**span, "attributes": {a["key"]: plain(a["value"]) for a in span["attributes"]}} for span in spans]

    def sessions(self) -> set[str]:
        return {span["attributes"]["langfuse.session.id"] for span in self.spans()}


def plain(value: dict[str, Any]) -> Any:
    return [v["stringValue"] for v in value["arrayValue"]["values"]] if "arrayValue" in value else value["stringValue"]


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Server:
    server = Server()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _, request: server.handle(request))
    return server


@pytest.fixture
def keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", KEY)
    monkeypatch.setenv("LANGFUSE_PROJECT_ID", "project-1")


def a_trace(tmp_path: Path) -> Path:
    """Two tasks, the first of them tried twice."""
    tracer = Tracer(tmp_path / "run-1", meta=META)
    cost = {"model": "some/model", "prompt_tokens": 10, "completion_tokens": 5, "cost": 0.25}
    unknown = {"model": "some/model", "prompt_tokens": None, "completion_tokens": None, "cost": None}
    tracer.emit("feature", {"id": "one", "goal": "Do one"})
    tracer.emit("model", {"step": 1, "content": "I try", "call": cost})
    tracer.emit("tool", {"step": 1, "name": "read_file", "arguments": {"path": "a"}, "ok": False, "output": KEY})
    tracer.emit("crash", {"error": "a bug", "traceback": "line 1"})
    tracer.emit("feature", {"id": "one", "goal": "Do one"})
    tracer.emit("checks", {"results": [{"name": "ruff", "ok": True, "report": ""}]})
    tracer.emit("review", {"verdict": "approve", "reasons": [], "call": unknown})
    tracer.emit("feature", {"id": "two", "goal": "Do two"})
    tracer.emit("judge", {"grade": "A", "detail": "right", "call": None})
    tracer.emit("stop", {"status": "done", "reason": "accepted", "steps": 1})
    return tracer.path


def send(path: Path, tags: list[str], session: str | None = None) -> None:
    langfuse = connect()
    assert langfuse
    langfuse.send(path, tags, session)


@pytest.mark.usefixtures("keys")
def test_each_task_is_one_session_tagged_with_the_run_and_the_version(tmp_path: Path, server: Server) -> None:
    send(a_trace(tmp_path), ["run-1"])
    [request] = server.requests
    assert str(request.url) == "https://cloud.langfuse.com/api/public/otel/v1/traces"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["langfuse-project-id"] == "project-1"
    assert request.headers["x-langfuse-ingestion-version"] == "4"

    spans = server.spans()
    assert server.sessions() == {"run-1/one", "run-1/two"}
    for span in spans:  # Langfuse filters by the attributes of every span, not only of the root
        attributes = span["attributes"]
        assert attributes["langfuse.trace.tags"] == ["run-1", "v007"] and attributes["langfuse.version"] == "v007"
        assert attributes["langfuse.session.id"] == f"run-1/{attributes['langfuse.trace.name']}"
    roots = [span for span in spans if "parentSpanId" not in span]
    assert [root["name"] for root in roots] == ["one", "one", "two"]  # a trace for each attempt
    assert len({span["spanId"] for span in spans}) == len(spans)
    parents = {root["traceId"]: root["spanId"] for root in roots}
    assert len(parents) == 3
    assert all(span["parentSpanId"] == parents[span["traceId"]] for span in spans if span not in roots)
    assert all(len(span["traceId"]) == 32 and len(span["spanId"]) == 16 for span in spans)


@pytest.mark.usefixtures("keys")
def test_every_event_becomes_an_observation_of_its_kind(tmp_path: Path, server: Server) -> None:
    send(a_trace(tmp_path), ["run-1"])
    spans = {span["name"]: span["attributes"] for span in server.spans()}
    kinds = {name: attributes["langfuse.observation.type"] for name, attributes in spans.items()}
    assert kinds == {
        "one": "span",
        "model": "generation",
        "read_file": "tool",
        "crash": "event",
        "checks": "guardrail",
        "review": "guardrail",
        "two": "span",
        "judge": "evaluator",
        "stop": "event",
    }
    model, tool = spans["model"], spans["read_file"]
    assert spans["one"]["langfuse.observation.input"] == "Do one"
    assert model["langfuse.observation.output"] == "I try"
    assert model["langfuse.observation.model.name"] == "some/model"
    assert json.loads(model["langfuse.observation.usage_details"]) == {"input": 10, "output": 5}
    assert json.loads(model["langfuse.observation.cost_details"]) == {"total": 0.25}
    assert json.loads(tool["langfuse.observation.input"]) == {"path": "a"}
    assert tool["langfuse.observation.output"] == "[redacted]"
    assert [name for name, span in spans.items() if span.get("langfuse.observation.level") == "ERROR"] == [
        "read_file",
        "crash",
    ]
    # what is not known is left out, not sent as 0
    assert not {"langfuse.observation.usage_details", "langfuse.observation.cost_details"} & spans["review"].keys()


@pytest.mark.usefixtures("keys")
def test_a_span_lasts_from_the_event_before_it(tmp_path: Path, server: Server) -> None:
    path = tmp_path / "trace.jsonl"
    start = {"time": "2026-01-01T00:00:01+00:00", "elapsed_s": 1.0}
    records = [
        {**start, "event": "run", "harness": "v007"},
        {"elapsed_s": 1.5, "event": "feature", "id": "one", "goal": "Do one"},
        {"elapsed_s": 4.25, "event": "model", "step": 1, "content": "", "call": None},
        {"elapsed_s": 5.0, "event": "stop", "status": "done", "reason": "", "steps": 1},
    ]
    path.write_text("\n".join(json.dumps(record) for record in records))
    send(path, ["run-1"])
    second = 1_000_000_000
    zero = 1_767_225_600 * second
    times = {s["name"]: (s["startTimeUnixNano"], s["endTimeUnixNano"]) for s in server.spans()}
    assert times == {
        "one": (str(zero + 3 * second // 2), str(zero + 5 * second)),
        "model": (str(zero + 3 * second // 2), str(zero + 17 * second // 4)),
        "stop": (str(zero + 5 * second), str(zero + 5 * second)),
    }


def test_without_keys_there_is_no_connection_and_no_message(capsys: pytest.CaptureFixture[str]) -> None:
    assert connect() is None
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    ("env", "problem"),
    [
        ({"LANGFUSE_SECRET_KEY": KEY}, "LANGFUSE_PROJECT_ID is not set"),
        ({"LANGFUSE_PROJECT_ID": "p", "LANGFUSE_SECRET_KEY": " "}, "LANGFUSE_SECRET_KEY is not set"),
        ({"LANGFUSE_BASE_URL": "http://langfuse.example"}, "LANGFUSE_BASE_URL"),
        ({"LANGFUSE_BASE_URL": "langfuse.example"}, "LANGFUSE_BASE_URL"),
        ({"LANGFUSE_BASE_URL": "https://"}, "LANGFUSE_BASE_URL"),
        ({"LANGFUSE_BASE_URL": "https://langfuse.example:port"}, "LANGFUSE_BASE_URL"),
        ({"LANGFUSE_BASE_URL": f"https://user:{KEY}@langfuse.example"}, "LANGFUSE_BASE_URL"),
    ],
)
def test_wrong_settings_are_named_and_nothing_is_sent(
    env: dict[str, str], problem: str, capsys: pytest.CaptureFixture[str]
) -> None:
    if "LANGFUSE_BASE_URL" in env:
        env = {**env, "LANGFUSE_SECRET_KEY": KEY, "LANGFUSE_PROJECT_ID": "p"}
    assert connect(env) is None
    out, err = capsys.readouterr()
    assert out == "" and problem in err and "nothing is sent" in err and err.count("\n") == 1
    assert KEY not in err


@pytest.mark.parametrize("base", ["https://us.cloud.langfuse.com/", "http://localhost:3000", "http://127.0.0.1:3000"])
def test_the_address_can_be_another_region_or_this_machine(tmp_path: Path, server: Server, base: str) -> None:
    langfuse = connect({"LANGFUSE_SECRET_KEY": KEY, "LANGFUSE_PROJECT_ID": "p", "LANGFUSE_BASE_URL": base})
    assert langfuse and KEY not in repr(langfuse)
    langfuse.send(a_trace(tmp_path), ["run-1"])
    assert str(server.requests[0].url) == f"{base.rstrip('/')}/api/public/otel/v1/traces"


def test_a_proxy_does_not_get_what_is_for_this_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    received: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            received.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_: object) -> None:
            pass

    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HTTP_PROXY", "http_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")  # nothing listens there
    with HTTPServer(("127.0.0.1", 0), Handler) as local:
        threading.Thread(target=local.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{local.server_port}"
        langfuse = connect({"LANGFUSE_SECRET_KEY": KEY, "LANGFUSE_PROJECT_ID": "p", "LANGFUSE_BASE_URL": base})
        assert langfuse
        langfuse.send(a_trace(tmp_path), ["run-1"])
        local.shutdown()
    assert received == ["/api/public/otel/v1/traces"] and capsys.readouterr().err == ""


@pytest.mark.usefixtures("keys")
def test_an_upload_does_not_wait_for_the_text_of_the_answer(
    tmp_path: Path, server: Server, capsys: pytest.CaptureFixture[str]
) -> None:
    def endless() -> Iterator[bytes]:
        pytest.fail("the text was read")
        yield b""

    server.answer = lambda: httpx.Response(200, content=endless())
    send(a_trace(tmp_path), ["run-1"])
    assert len(server.requests) == 1 and capsys.readouterr().err == ""


@pytest.mark.usefixtures("keys")
def test_a_trace_without_a_task_is_not_sent(tmp_path: Path, server: Server, capsys: pytest.CaptureFixture[str]) -> None:
    send(Tracer(tmp_path, meta=META).path, ["run-1"])
    assert not server.requests and capsys.readouterr().err == ""


@pytest.mark.usefixtures("keys")
def test_long_and_non_ascii_names_become_ones_langfuse_accepts(tmp_path: Path, server: Server) -> None:
    tracer = Tracer(tmp_path, meta=META)
    tracer.emit("feature", {"id": "x" * 300, "goal": "Do it"})
    sessions = ["e/ä", "e/ö", "e/" + "x" * 300 + "1", "e/" + "x" * 300 + "2", "e/\udcff"]
    for session in sessions:
        send(tracer.path, ["e"], session)
    names = {span["attributes"]["langfuse.trace.name"] for span in server.spans()}
    assert len(server.sessions()) == len(sessions) and len(names) == 1
    assert all(name.isascii() and len(name) <= 200 for name in server.sessions() | names)


def refuse() -> httpx.Response:
    raise httpx.ConnectError(f"cannot connect with {KEY}")


@pytest.mark.usefixtures("keys")
@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (lambda: httpx.Response(401, text=f"bad key {KEY}"), "HTTP 401"),
        (lambda: httpx.Response(307, headers={"location": "https://elsewhere.example"}), "HTTP 307"),
        (refuse, "ConnectError"),
    ],
    ids=["refused", "redirect", "no connection"],
)
def test_a_failed_upload_is_one_line_without_the_key(
    tmp_path: Path,
    server: Server,
    capsys: pytest.CaptureFixture[str],
    answer: Callable[[], httpx.Response],
    problem: str,
) -> None:
    server.answer = answer
    send(a_trace(tmp_path), ["run-1"])
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1 and problem in err and KEY not in err
    assert len(server.requests) == 1  # a redirect would take the trace somewhere else


def test_a_key_that_fits_no_header_is_a_failed_upload(
    tmp_path: Path, server: Server, capsys: pytest.CaptureFixture[str]
) -> None:
    langfuse = connect({"LANGFUSE_SECRET_KEY": "schlüssel", "LANGFUSE_PROJECT_ID": "p"})
    assert langfuse
    langfuse.send(a_trace(tmp_path), ["run-1"])
    err = capsys.readouterr().err
    assert "UnicodeEncodeError" in err and "schl" not in err and not server.requests


@pytest.fixture
def job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The command for a job with two tasks, of which the first one fails once."""
    monkeypatch.chdir(tmp_path)
    model = ScriptedModel([RuntimeError("a bug"), say("did one"), say("did two")])
    monkeypatch.setattr("harness.models.chat_model", lambda *_: model)
    monkeypatch.setattr("harness.cli.load_config", lambda: Config(harness=HarnessConfig(parts=["Budget"])))
    Path("ws").mkdir()
    for id in ("one", "two"):
        Path(f"{id}.toml").write_text(f'id = "{id}"\ngoal = "Create a file"\nacceptance = ["a"]\n')
    return ["run", "ws", "--task", "one.toml", "--task", "two.toml"]


@pytest.mark.usefixtures("keys")
def test_a_job_sends_a_session_for_each_of_its_tasks(job: list[str], server: Server) -> None:
    assert main(job) == 0
    [run] = Path("runs").iterdir()
    assert len(server.requests) == 1 and server.sessions() == {f"{run.name}/one", f"{run.name}/two"}
    assert server.spans()[0]["attributes"]["langfuse.trace.tags"][0] == run.name


@pytest.mark.usefixtures("keys")
def test_a_failed_upload_does_not_change_the_result_of_a_job(
    job: list[str], server: Server, capsys: pytest.CaptureFixture[str]
) -> None:
    server.answer = refuse
    assert main(job) == 0
    assert "two: passed after 1 attempt" in capsys.readouterr().out


def stop() -> httpx.Response:
    raise KeyboardInterrupt


@pytest.mark.usefixtures("keys")
def test_ctrl_c_during_the_upload_ends_only_the_upload(
    job: list[str], server: Server, capsys: pytest.CaptureFixture[str]
) -> None:
    server.answer = stop
    assert main(job) == 0
    out, err = capsys.readouterr()
    assert "two: passed after 1 attempt" in out and "not sent to Langfuse" in err and "resume" not in err


@pytest.mark.usefixtures("keys")
@pytest.mark.parametrize("answer", [lambda: httpx.Response(200), stop], ids=["sent", "Ctrl-C"])
def test_a_job_that_the_sandbox_ended_is_sent_too(
    job: list[str], server: Server, monkeypatch: pytest.MonkeyPatch, answer: Callable[[], httpx.Response]
) -> None:
    def no_sandbox(*_: Any, emit: Callable[..., None], **__: Any) -> None:
        emit("feature", {"id": "one", "goal": "Do one"})
        raise SandboxError("no Docker")

    server.answer = answer
    monkeypatch.setattr("harness.cli.run_job", no_sandbox)
    assert main(job) == 1
    assert len(server.requests) == 1


def evaluate(tmp_path: Path, session: Callable[..., RunResult], workers: int = 1, repeat: int = 1) -> int:
    configs = [EvalConfig(name, HarnessConfig(parts=["Budget"])) for name in ("bare", "full")]
    config = Config(sandbox=SandboxConfig(kind="local"))
    out, tasks = tmp_path / "eval-1", ["chunk", "roman"]
    runner = LocalRunner()
    return len(
        run_eval(
            SUITE,
            configs,
            config,
            ScriptedModel([]),
            out,
            tasks,
            repeat,
            runner,
            session=session,
            workers=workers,
            meta=META,
        )
    )


def done(*args: Any, **kwargs: Any) -> RunResult:
    return RunResult("done", answer="done")


@pytest.mark.usefixtures("keys")
@pytest.mark.parametrize("workers", [1, 3])
def test_an_eval_sends_a_session_for_each_run(tmp_path: Path, server: Server, workers: int) -> None:
    assert evaluate(tmp_path, done, workers, repeat=2) == 8
    runs = {(config, f"{task}-{n}") for config in ("bare", "full") for task in ("chunk", "roman") for n in (1, 2)}
    assert len(server.requests) == 8 and server.sessions() == {f"eval-1/{config}/{run}" for config, run in runs}
    for span in server.spans():
        _, config, _ = span["attributes"]["langfuse.session.id"].split("/")
        assert span["attributes"]["langfuse.trace.tags"] == ["eval-1", config, "v007"]


@pytest.mark.usefixtures("keys")
def test_a_failed_upload_does_not_stop_an_eval(tmp_path: Path, server: Server) -> None:
    server.answer = refuse
    assert evaluate(tmp_path, done) == 4
    assert len(json.loads((tmp_path / "eval-1/results.json").read_text())) == 4


@pytest.mark.usefixtures("keys")
def test_a_run_is_saved_before_it_is_sent(tmp_path: Path, server: Server) -> None:
    server.answer = stop
    with pytest.raises(KeyboardInterrupt):
        evaluate(tmp_path, done)
    assert len(json.loads((tmp_path / "eval-1/results.json").read_text())) == 1


@pytest.mark.usefixtures("keys")
def test_a_run_that_was_stopped_is_not_sent(tmp_path: Path, server: Server) -> None:
    with pytest.raises(EvalStopped):
        evaluate(tmp_path, lambda *_, **__: RunResult("rate_limited", reason="daily cap"))
    assert not server.requests

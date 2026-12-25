"""Optional upload of finished traces to Langfuse, as OpenTelemetry spans. Off unless its keys are set.

It sends what is in the JSONL trace, from which `trace.py` has removed tokens and keys, and two names that are sent as
they are: that of the run's folder, which for a job contains the workspace folder's name, and in an eval that of the
configuration.
"""

import hashlib
import json
import os
import secrets
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from harness.trace import read_trace

DEFAULT_URL = "https://cloud.langfuse.com"
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
TIMEOUT_S = 10
MAX_NAME = 200
KINDS = {
    "model": "generation",
    "tool": "tool",
    "checks": "guardrail",
    "review": "guardrail",
    "screen": "guardrail",
    "judge": "evaluator",
}
"""The observation type of each trace event. Every other one is an "event", a point in time."""


@dataclass(frozen=True)
class Langfuse:
    url: str
    project: str
    key: SecretStr

    def send(self, trace: Path, tags: list[str], session: str | None = None) -> None:
        """Upload a finished trace. A failure is only reported: it must not change what became of the run.

        The first tag is the name of the run. Without `session`, each task in the trace is a session of its own.
        """
        headers = {
            "Authorization": f"Bearer {self.key.get_secret_value()}",
            "langfuse-project-id": self.project,
            "x-langfuse-ingestion-version": "4",
        }
        try:
            records = read_trace(trace)
            if not any(record["event"] == "feature" for record in records):
                return  # no task was worked on
            body = request_body(records, tags, session)
            # only an address on this machine can be http, and a proxy would get the key unencrypted
            use_proxy = httpx.URL(self.url).scheme == "https"
            # a stream, to need only the status: the rest of an answer could take forever
            with httpx.stream(
                "POST", self.url, json=body, headers=headers, timeout=TIMEOUT_S, trust_env=use_proxy
            ) as response:
                pass
        except Exception as exc:  # whatever is wrong, the run is over; the text may quote the key
            problem = type(exc).__name__
        else:
            if response.is_success:
                return
            problem = f"HTTP {response.status_code}"
        print(f"warning: {trace} was not sent to Langfuse: {problem}", file=sys.stderr)


def connect(env: Mapping[str, str] = os.environ) -> Langfuse | None:
    """Where to send traces, or None: without a message if no key is set, with one if the settings are wrong."""
    names = ("LANGFUSE_SECRET_KEY", "LANGFUSE_PROJECT_ID")
    key, project = (env.get(name, "").strip() for name in names)
    if not key and not project:
        return None
    base = env.get("LANGFUSE_BASE_URL", "").strip() or DEFAULT_URL
    if not key or not project:
        problem = f"{names[1] if key else names[0]} is not set"
    elif not is_safe(base):
        problem = "LANGFUSE_BASE_URL must be an https address without a login (http only for this machine)"
    else:
        return Langfuse(f"{base.rstrip('/')}/api/public/otel/v1/traces", project, SecretStr(key))
    print(f"warning: nothing is sent to Langfuse: {problem}", file=sys.stderr)
    return None


def is_safe(address: str) -> bool:
    try:
        url = httpx.URL(address)
    except httpx.InvalidURL:
        return False
    encrypted = url.scheme == "https" or (url.scheme == "http" and url.host in LOCAL_HOSTS)
    return encrypted and bool(url.host) and not url.userinfo  # httpx would send a login instead of the key


def request_body(records: list[dict[str, Any]], tags: list[str], session: str | None) -> dict[str, Any]:
    """An OTLP request with one Langfuse trace for each session of a worker."""
    zero = datetime.fromisoformat(records[0]["time"]).timestamp() - records[0]["elapsed_s"]
    version = records[0]["harness"]
    starts = [i for i, record in enumerate(records) if record["event"] == "feature"]
    spans = []
    for start, end in pairwise([*starts, len(records)]):
        task = records[start]["id"]
        common = {
            "langfuse.session.id": valid_name(session or f"{tags[0]}/{task}"),
            "langfuse.trace.name": valid_name(task),
            "langfuse.trace.tags": [*tags, version],
            "langfuse.version": version,
        }
        spans += trace_spans(records[start:end], common, zero)
    resource = {"attributes": attributes({"service.name": "harness-lab"})}
    scope_spans = [{"scope": {"name": "harness"}, "spans": spans}]
    return {"resourceSpans": [{"resource": resource, "scopeSpans": scope_spans}]}


def valid_name(name: str) -> str:
    """Langfuse takes only ASCII and a limited length. A name that has to change gets a hash, so it stays unique."""
    if name.isascii() and len(name) <= MAX_NAME:
        return name
    name = name.encode("ascii", "backslashreplace").decode()
    digest = hashlib.sha256(name.encode()).hexdigest()[:16]
    return f"{name[: MAX_NAME - len(digest) - 1]}-{digest}"


def trace_spans(records: list[dict[str, Any]], common: dict[str, Any], zero: float) -> list[dict[str, Any]]:
    """The root span, for the "feature" event, and one below it for every later event.

    A trace has only the time at which something ended, so a span starts at the event before it.
    """
    trace_id, root_id = secrets.token_hex(16), secrets.token_hex(8)

    def span(span_id: str, name: str, start: float, end: float, data: dict[str, Any]) -> dict[str, Any]:
        return {
            "traceId": trace_id,
            "spanId": span_id,
            "name": name,
            "kind": 1,
            "startTimeUnixNano": nanoseconds(zero + start),
            "endTimeUnixNano": nanoseconds(zero + end),
            "attributes": attributes(common | {f"langfuse.observation.{key}": value for key, value in data.items()}),
        }

    feature = records[0]
    data = {"type": "span", "input": feature["goal"]}
    spans = [span(root_id, feature["id"], feature["elapsed_s"], records[-1]["elapsed_s"], data)]
    for before, record in pairwise(records):
        data, end = observation(record), record["elapsed_s"]
        start = end if data["type"] == "event" else before["elapsed_s"]
        name = record["name"] if record["event"] == "tool" else record["event"]
        spans.append(span(secrets.token_hex(8), name, start, end, data) | {"parentSpanId": root_id})
    return spans


def observation(record: dict[str, Any]) -> dict[str, Any]:
    event = record["event"]
    data: dict[str, Any] = {"type": KINDS.get(event, "event")}
    if event == "model":
        data["output"] = record["content"]
    elif event == "tool":
        data |= {"input": record["arguments"], "output": record["output"]}
    else:
        data["output"] = {k: v for k, v in record.items() if k not in ("time", "elapsed_s", "event", "call")}
    if event == "crash" or record.get("ok") is False or record.get("status", "done") != "done":
        data["level"] = "ERROR"
    if call := record.get("call"):
        data["model.name"] = call["model"]
        if call["prompt_tokens"] is not None:
            data["usage_details"] = {"input": call["prompt_tokens"], "output": call["completion_tokens"]}
        if call["cost"] is not None:
            data["cost_details"] = {"total": call["cost"]}
    return data


def attributes(values: dict[str, Any]) -> list[dict[str, Any]]:
    """OTLP attributes: text as it is, tags as a list, and anything else as JSON."""
    return [{"key": key, "value": attribute(key, value)} for key, value in values.items()]


def attribute(key: str, value: Any) -> dict[str, Any]:
    if key == "langfuse.trace.tags":
        return {"arrayValue": {"values": [{"stringValue": tag} for tag in value]}}
    return {"stringValue": value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}


def nanoseconds(seconds: float) -> str:
    """OTLP/JSON writes 64-bit numbers as text."""
    return str(round(seconds * 1000) * 1_000_000)

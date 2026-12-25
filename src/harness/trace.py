"""Traces: every event of a run as one JSON line, plus a self-contained HTML view of it.

You can't improve a harness you can't see. The trace is the raw material for evals and for
learning from failures (see lessons.py).
"""

import html
import json
import os
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

from harness.agent import Emit
from harness.config import Config, Role

SECRET_PATTERNS = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,})")
SECRET_ENV = re.compile(r"(TOKEN|KEY|SECRET|PASSWORD)", re.IGNORECASE)


def secret_values(env: dict[str, str] | None = None) -> list[str]:
    env = dict(os.environ) if env is None else env
    values = (v.strip() for k, v in env.items() if SECRET_ENV.search(k))
    return [v for v in values if len(v) >= 8]


def redact(value: Any, secrets: list[str]) -> Any:
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[redacted]")
        return SECRET_PATTERNS.sub("[redacted]", value)
    if isinstance(value, dict):
        return {k: redact(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, secrets) for v in value]
    return value


def run_meta(config: Config, version: str) -> dict[str, Any]:
    """What produced a run: the worker's model, the version of the harness, and the model of every role.

    Hosted model names can point to a different model later, so it names the endpoints too.
    """
    models = {role: config.model(role) for role in get_args(Role)}
    roles = {
        role: {"provider": model.provider, "model": model.model, "base_url": model.endpoint()}
        for role, model in models.items()
    }
    return {**roles["worker"], "harness": version, "roles": roles}


class Tracer:
    def __init__(self, run_dir: Path, secrets: list[str] | None = None, meta: dict[str, Any] | None = None) -> None:
        run_dir.mkdir(parents=True, exist_ok=True)
        self.path = run_dir / "trace.jsonl"
        self._secrets = secret_values() if secrets is None else secrets
        self._started = time.monotonic()
        if self.path.exists() and not self.path.read_bytes().endswith(b"\n"):  # a stop cut the last event short
            with self.path.open("a") as fh:
                fh.write("\n")
        if meta:
            self.emit("run", meta)

    def emit(self, event: str, data: dict[str, Any]) -> None:
        record = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "elapsed_s": round(time.monotonic() - self._started, 2),
            "event": event,
            **data,
        }
        with self.path.open("a") as fh:
            fh.write(json.dumps(redact(record, self._secrets), ensure_ascii=False) + "\n")


def new_run_dir(base: Path, label: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return base / f"{stamp}-{re.sub(r'[^a-z0-9-]+', '-', label.lower()).strip('-')}"


def fan_out(*emits: Emit) -> Emit:
    def emit(event: str, data: dict[str, Any]) -> None:
        for e in emits:
            e(event, data)

    return emit


def read_trace(path: Path) -> list[dict[str, Any]]:
    # not `splitlines`: it also splits at characters that JSON leaves as they are, such as U+2028
    return [json.loads(line) for line in path.read_text().split("\n") if line.strip()]


# ── HTML view ──────────────────────────────────────────────────────────────────

CSS = """
body{font:14px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:60rem;padding:0 1rem;
color:#1d2733;background:#f7f6f2}
h1{font-size:1.4rem} .meta{color:#5b6878} .ev{border-left:3px solid #c9d2dc;padding:.4rem .8rem;
margin:.5rem 0;background:#fff}
.ev.ok{border-color:#2e9e5b} .ev.bad{border-color:#d0453a} .ev.info{border-color:#1f6fb2} .ev.warn{border-color:#d69b13}
.filters{display:flex;flex-wrap:wrap;gap:.5rem;margin:1rem 0}
.filters button{border:1px solid #8b98a7;border-radius:4px;
padding:.35rem .7rem;background:#fff;color:inherit;cursor:pointer}
.filters button[aria-pressed="false"]{opacity:.6;text-decoration:line-through}
.t{color:#5b6878;font:12px ui-monospace,monospace;margin-right:.6rem} pre{white-space:pre-wrap;margin:.4rem 0;
font:12px/1.45 ui-monospace,monospace;background:#f1f3f5;padding:.5rem;border-radius:4px;max-height:24rem;overflow:auto}
summary{cursor:pointer} .stats span{margin-right:1.2rem}
@media (prefers-color-scheme:dark){body{background:#0d151e;color:#e6edf3}.ev{background:#152230}pre{background:#0d151e}}
"""

FILTERS = (
    ("model", "Model calls"),
    ("tool", "Tool calls"),
    ("checks", "Checks"),
    ("review", "Reviews"),
    ("rest", "The rest"),
)

FILTER_SCRIPT = """document.querySelectorAll("[data-filter]").forEach(button => {
  button.addEventListener("click", () => {
    const kind = button.dataset.filter;
    const visible = button.getAttribute("aria-pressed") !== "true";
    button.setAttribute("aria-pressed", String(visible));
    document.querySelectorAll(`.ev[data-kind="${kind}"]`).forEach(row => { row.hidden = !visible; });
  });
});
"""


def _pre(text: Any) -> str:
    return f"<pre>{html.escape(str(text))}</pre>"


def _dollars(cost: float | None) -> str:
    if cost is None:
        return "unknown cost"
    return "under $0.0001" if 0 < cost < 0.0001 else f"${cost:.4f}"


def _call(record: dict[str, Any]) -> str:
    """The model call behind an event, for its headline. Older traces have none."""
    if not (call := record.get("call")):
        return ""
    prompt, completion = call["prompt_tokens"], call["completion_tokens"]
    tokens = "unknown tokens" if prompt is None else f"{prompt}+{completion} tokens"
    return f" · {html.escape(str(call['model']))} · {tokens} · {_dollars(call['cost'])}"


def _row(record: dict[str, Any]) -> tuple[str, str, str]:
    """(css class, headline, details html)."""
    e = record["event"]
    if e == "run":
        roles = [f"{role}: {' · '.join(model.values())}" for role, model in record.get("roles", {}).items()]
        return (
            "info",
            f"run · {html.escape(str(record['provider']))} · <b>{html.escape(str(record['model']))}</b>",
            f"<span class='meta'> {html.escape(f'{record["base_url"]} · harness {record["harness"]}')}</span>"
            + (_pre("\n".join(roles)) if roles else ""),  # older traces name only the worker
        )
    if e == "start":
        return (
            "info",
            "session started",
            f"<details><summary>system prompt</summary>{_pre(record['system'])}</details>"
            f"<details open><summary>task</summary>{_pre(record['task'])}</details>",
        )
    if e == "feature":
        return "info", f"feature <b>{html.escape(record['id'])}</b>: {html.escape(record['goal'])}", ""
    if e == "model":
        call = _call(record) or f" · {record.get('prompt_tokens', 0)}+{record.get('completion_tokens', 0)} tokens"
        text = record.get("content") or ""
        return "", f"step {record['step']} · model{call}", _pre(text) if text.strip() else ""
    if e == "tool":
        args = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)[:80]}" for k, v in record["arguments"].items())
        return (
            "ok" if record["ok"] else "bad",
            f"step {record['step']} · <b>{html.escape(record['name'])}</b>({html.escape(args)})",
            f"<details><summary>output</summary>{_pre(record['output'])}</details>",
        )
    if e == "checks":
        ok = all(r["ok"] for r in record["results"])
        names = ", ".join(f"{r['name']} {'✓' if r['ok'] else '✗'}" for r in record["results"])
        details = "".join(_pre(f"{r['name']}:\n{r['report']}") for r in record["results"] if not r["ok"])
        return "ok" if ok else "bad", f"checks: {names}", details
    if e == "review":
        reasons = "\n".join(f"- {r}" for r in record["reasons"])
        return (
            "ok" if record["verdict"] == "approve" else "bad",
            f"review: {record['verdict']}{_call(record)}",
            _pre(reasons) if reasons else "",
        )
    if e == "review_passthrough":
        return "warn", "review: let through without approval, no review rounds left", ""
    if e == "screen":
        css = {"clean": "ok", "flagged": "bad"}.get(record["verdict"], "warn")
        headline = f"screen: {html.escape(record['tool'])} {record['verdict']}{_call(record)}"
        return css, headline, _pre(record["detail"]) if record["detail"] else ""
    if e == "judge":
        css = {"A": "ok", "B": "ok", "F": "bad"}.get(record["grade"], "warn")
        return css, f"judge: {record['grade'] or 'not graded'}{_call(record)}", _pre(record["detail"])
    if e in ("gate", "stuck"):
        return "warn", e, _pre(record.get("feedback", f"repeated a failing call {record.get('repeats')} times"))
    if e == "reset":
        return "warn", f"context reset at {record['prompt_tokens']} tokens{_call(record)}", _pre(record["note"])
    if e == "crash":
        return "bad", f"crashed: {html.escape(record['error'])}", _pre(record["traceback"])
    if e == "stop":
        return (
            "ok" if record["status"] == "done" else "bad",
            f"stopped: <b>{record['status']}</b> after {record['steps']} steps ({html.escape(record['reason'])})",
            "",
        )
    return "", html.escape(e), _pre(json.dumps(record, ensure_ascii=False, indent=1))


@dataclass(frozen=True)
class TraceSummary:
    model_calls: int
    tool_calls: int
    failed_tool_calls: int
    tokens: int
    cost: float
    """Dollars of the calls whose cost is known."""
    unknown_costs: int
    """Model calls whose cost is not known."""
    duration_s: float
    uncounted: int = 0
    """Model calls whose tokens the provider did not count. They are missing in `tokens`."""

    def parts(self) -> tuple[str, ...]:
        cost = _dollars(self.cost)
        if self.unknown_costs:
            known = self.unknown_costs < self.model_calls
            cost = f"{cost} + {self.unknown_costs} calls of unknown cost" if known else _dollars(None)
        return (
            f"{self.model_calls} model calls",
            f"{self.tool_calls} tool calls ({self.failed_tool_calls} failed)",
            f"{self.tokens} tokens",
            cost,
            f"{self.duration_s:.0f}s",
        )

    def line(self) -> str:
        return " · ".join(self.parts())


def summarize_trace(records: Iterable[dict[str, Any]]) -> TraceSummary:
    """Counts every model call: the worker's, the reviewer's, the screener's and those for handoff notes.

    Not the judge's, which grades a run and is no part of it.
    """
    items = [r for r in records if r["event"] != "judge"]
    # older traces have the worker's tokens in the event itself, and no costs
    calls = [r.get("call") or r for r in items if r["event"] == "model" or r.get("call")]
    costs = [c.get("cost") for c in calls]
    known = [cost for cost in costs if cost is not None]
    tools = [r for r in items if r["event"] == "tool"]
    failed = sum(not t["ok"] for t in tools)
    tokens = sum((c.get("prompt_tokens") or 0) + (c.get("completion_tokens") or 0) for c in calls)
    uncounted = sum(c.get("prompt_tokens") is None for c in calls)
    duration_s = float(items[-1]["elapsed_s"]) if items else 0.0
    unknown = len(costs) - len(known)
    return TraceSummary(len(calls), len(tools), failed, tokens, sum(known), unknown, duration_s, uncounted)


def render_html(records: Iterable[dict[str, Any]], title: str, summary: TraceSummary | None = None) -> str:
    records = list(records)
    stats = summarize_trace(records) if summary is None else summary
    rows = []
    for record in records:
        css, headline, details = _row(record)
        event = record["event"]
        kind = "review" if event == "review_passthrough" else event
        kind = kind if kind in ("model", "tool", "checks", "review") else "rest"
        rows.append(
            f'<div class="ev {css}" data-kind="{kind}"><span class="t">{record.get("elapsed_s", 0):>7.1f}s</span>'
            f"{headline}{details}</div>"
        )
    stats_html = "".join(f"<span>{part}</span>" for part in stats.parts())
    filters_html = "".join(
        f'<button type="button" data-filter="{kind}" aria-pressed="true">{label}</button>' for kind, label in FILTERS
    )
    return (
        f"<!doctype html><html lang='en'><meta charset='utf-8'><title>{html.escape(title)}</title><style>{CSS}</style>"
        f"<h1>{html.escape(title)}</h1><p class='stats meta'>{stats_html}</p>"
        f"<div class='filters' role='group' aria-label='Filter trace events'>{filters_html}</div>"
        f"{''.join(rows)}<script>{FILTER_SCRIPT}</script></html>"
    )


def write_html(
    trace: Path,
    records: Iterable[dict[str, Any]] | None = None,
    summary: TraceSummary | None = None,
) -> Path:
    out = trace.with_suffix(".html")
    items = read_trace(trace) if records is None else list(records)
    out.write_text(render_html(items, f"Trace · {trace.parent.name}", summary=summary))
    return out

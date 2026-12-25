"""Improving the harness, one round at a time: the round itself, and the rule that keeps a new version or rolls it back.

A round is a LangGraph graph: measure the version in use, then let the improver call one tool after the other. Both of
its proposals stop the graph at an interrupt until a person decides. No model has a say in the rule.
"""

import time
import tomllib
from collections.abc import Callable
from contextvars import Context
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from difflib import unified_diff
from pathlib import Path
from typing import Any, Literal, TypedDict, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    messages_from_dict,
    messages_to_dict,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt
from pydantic import ValidationError

from harness.agent import Emit
from harness.checkpoint import open_checkpoint
from harness.config import Config, parse_config
from harness.cost import Spending
from harness.fence import ImproveSettings, refused_settings
from harness.grading import Split
from harness.improver import Averages, Study, first_call, improver, improver_tools, instructions
from harness.parts.tool_repair import argument_error, repaired
from harness.parts.tools import ToolError, problems
from harness.purse import Cost, Purse, TooExpensive
from harness.results import MEASURES, UNGRADED, Outcome, average
from harness.rounds import Bench, Lab, RoundError, following
from harness.trace import Tracer

RULED = {
    "pass_rate": "pass_rate",
    "judge_score": "judge_score",
    "dollars_per_task": "dollars",
    "minutes_per_task": "minutes",
}
"""The measures that `improve.toml` sets limits for, under its names, and what `results.py` calls them."""
LESS_IS_BETTER = {"dollars_per_task", "minutes_per_task"}


@dataclass(frozen=True)
class Verdict:
    kept: bool
    reasons: list[str]
    """A sentence for each thing that decided it, and for each measure that could not be compared."""


def verdict(before: list[Outcome], after: list[Outcome], settings: ImproveSettings) -> Verdict:
    """Whether the version with the runs `after` replaces the one with the runs `before`, all on held-out tasks.

    It has to meet the objectives, get better by more than the noise in at least one measure and worse by more than the
    tolerance in none. What is known for only one of them counts against the new one, since it may be worse.
    """
    if not after or {o.task for o in before} != {o.task for o in after}:
        raise ValueError("two versions can only be compared on the same tasks")
    objectives, noise, tolerance = (
        table.model_dump() for table in (settings.objectives, settings.noise, settings.tolerance)
    )
    against: list[str] = []
    better: list[str] = []
    notes: list[str] = []
    if missing := sum(o.grade == UNGRADED for o in [*before, *after]):  # the averages would cover different answers
        against.append(f"judge_score: the judge could not grade {missing} of the answers")
    for name, measure in RULED.items():
        old, new = average(before, measure), average(after, measure)
        if old is None or new is None:
            if (old is None) == (new is None):
                notes.append(f"{name}: measured for neither version")
            else:
                which = "the version in use" if old is None else "the new version"
                against.append(f"{name}: not known for {which}")
            continue
        show = MEASURES[measure].show
        if name in objectives and _rounded(new) < objectives[name]:
            against.append(f"{name}: {show(new)} is below the objective of {show(objectives[name])}")
        change = f"{name}: {show(old)} to {show(new)}"
        gain = _rounded(old - new if name in LESS_IS_BETTER else new - old)
        if gain > noise[name]:
            better.append(f"{change}, better by more than the noise ({show(noise[name])})")
        if gain < -tolerance[name]:
            against.append(f"{change}, worse by more than the tolerance ({show(tolerance[name])})")
    if not better:
        against.append("no measure is better by more than its noise")
    return Verdict(not against, [*against, *better, *notes])


def _rounded(value: float) -> float:
    """Without the last digits of floating-point numbers, in which 0.65 - 0.6 is more than 0.05."""
    return round(value, 9)


HELD_OUT_RUNS = 2
"""How often each held-out task runs per version. The tasks to study run once."""
MAX_REPLIES = 60
"""Ends the round of an improver that gets nowhere."""
THREAD: RunnableConfig = {"configurable": {"thread_id": "round"}, "recursion_limit": 3 * MAX_REPLIES}
BEGIN = "Begin the round. Go on with one tool call at a time until your recipe is approved."
GO_ON = "Nothing was done, because you called no tool. Call exactly one."


class State(TypedDict, total=False):
    """A round as it is saved after every step. Plain values, so the file never makes the harness load a class."""

    started: str
    study: Literal["eval", "tiny"]
    """The split with the tasks that the improver may study."""
    version: str
    settings: str
    rules: str
    """The version in use when the round began, and the text of its two files."""
    recipe: str
    recipe_text: str
    limits: str
    """`improve.toml` as it was then."""
    messages: list[dict[str, Any]]
    replies: int
    tried: dict[str, str] | None
    """The approved version."""
    verdict: dict[str, Any] | None
    new_recipe: dict[str, str] | None
    decisions: list[dict[str, Any]]
    ended: str
    """Why the round is over."""


@dataclass(frozen=True)
class Decision:
    """A person's answer to a proposal."""

    approved: bool
    by: str
    reason: str = ""


@dataclass
class Steps:
    """The steps of the graph. Each may run again after a stop, so whatever it writes can be written twice."""

    lab: Lab
    bench: Bench
    model: Callable[[Config], BaseChatModel]
    """The improver's, by the settings of the version in use."""
    study: Literal["eval", "tiny"] = "eval"
    show: Emit = lambda *_: None

    def begin(self, state: State) -> State:
        recipe = self.lab.newest_recipe()
        return {
            "started": now(),
            "study": self.study,
            "version": self.lab.newest_version(),
            "settings": self.lab.settings.read_text(),
            "rules": self.lab.rules.read_text(),
            "recipe": recipe.stem,
            "recipe_text": recipe.read_text(),
            "limits": (self.lab.root / "improve.toml").read_text(),
            "messages": [],
            "replies": 0,
            "tried": None,
            "verdict": None,
            "new_recipe": None,
            "decisions": [],
            "ended": "",
        }

    def baseline(self, state: State) -> State:
        try:
            self.measured(state, state["version"], state["settings"], state["rules"])
        except TooExpensive as exc:
            return {"ended": f"stopped: the version in use could not be measured: {exc}"}
        return {}

    def think(self, state: State) -> State:
        try:
            self.purse(state).check()
        except TooExpensive as exc:
            return {"ended": f"stopped: {exc}"}
        started = time.monotonic()
        tools, config = self.tools(state, {}), parse_config(state["settings"], env={})
        model, system = self.model(config), SystemMessage(instructions(state["recipe_text"]))
        reply = improver(model, tools).invoke([system, HumanMessage(BEGIN), *messages(state)])
        call, seconds = Spending(config.prices).record(model, reply), round(time.monotonic() - started, 1)
        self.trace("model", {"content": reply.text, "call": call, "seconds": seconds})
        reply = first_call(repaired(reply, {tool.name for tool in tools}))
        new: list[AnyMessage] = [reply] if reply.tool_calls else [HumanMessage(GO_ON)]
        if not reply.tool_calls and reply.text.strip():
            new.insert(0, reply)
        update: State = {"messages": added(state, new), "replies": state["replies"] + 1}
        if not reply.tool_calls and update["replies"] >= MAX_REPLIES:
            update["ended"] = out_of_replies()
        return update

    def act(self, state: State) -> State:
        """The one call of the last reply. A proposal stops here until a person has decided, then this runs again."""
        reply = cast(AIMessage, messages(state)[-1])
        call, update = reply.tool_calls[0], State()
        tools = {tool.name: tool for tool in self.tools(state, update)}
        if call["name"] not in tools:
            answer = f"error: unknown tool {call['name']!r}. Available: {', '.join(tools)}"
        elif error := argument_error(reply, call):
            answer = f"error: {error}"
        else:
            answer = str(tools[call["name"]].invoke(call["args"]))
        ok = not answer.startswith("error: ")
        self.trace("tool", {"name": call["name"], "arguments": call["args"], "ok": ok, "output": answer, "seconds": 0})
        update["messages"] = added(state, [ToolMessage(answer, tool_call_id=call["id"], name=call["name"])])
        if state["replies"] >= MAX_REPLIES and not update.get("ended"):
            update["ended"] = out_of_replies()
        return update

    def record(self, state: State) -> None:
        write_record(self.lab, state, self.purse(state))

    def tools(self, state: State, update: State) -> list[StructuredTool]:
        """The improver's tools in this state. What they decide goes into `update`."""

        def propose_change(changed: str, why: str, harness_toml: str, agents_md: str) -> str:
            if state["tried"]:
                raise ToolError("a version was approved already in this round, and a round measures only one")
            new = {
                "harness_toml": ended_line(harness_toml) or state["settings"],
                "agents_md": ended_line(agents_md) or state["rules"],
            }
            check_text(changed, why, *new.values())
            if reasons := self.refused(state, new["harness_toml"], new["agents_md"]):
                raise ToolError("refused, and nobody was asked: " + "; ".join(reasons))
            shown = [
                *unified(state["settings"], new["harness_toml"], "harness.toml"),
                *unified(state["rules"], new["agents_md"], "AGENTS.md"),
            ]
            decision = ask("a new version", f"{changed}\n\nWhy: {why}\n\n" + "\n".join(shown))
            update["decisions"] = [*state["decisions"], {"about": "version", "changed": changed, **decision}]
            if not decision["approved"]:
                return rejected(decision)
            name, model = self.lab.next_version(), parse_config(state["settings"], env={}).model("improver").model
            update["tried"] = {
                "name": name,
                "changed": changed,
                "why": why,
                "model": model,
                "approved_by": decision["by"],
                **new,
            }
            return f"Approved as {name}. Measure it now with run_evaluation."

        def run_evaluation() -> str:
            if not (tried := state["tried"]):
                raise ToolError("there is no approved version; propose a change first")
            if state["verdict"]:
                raise ToolError("it is measured already; propose a better recipe now")
            try:
                in_use = self.measured(state, state["version"], state["settings"], state["rules"])
                new = self.measured(state, tried["name"], tried["harness_toml"], tried["agents_md"])
            except TooExpensive as exc:
                update["verdict"] = {"kept": False, "reasons": [f"it could not be measured: {exc}"]}
                return f"{tried['name']} was rolled back, because it could not be measured: {exc}"
            limits = parse_settings(state["limits"])
            found = verdict(in_use.held_out, new.held_out, limits)
            update["verdict"] = {
                **asdict(found),
                "held_out": {"before": averages(in_use.held_out), "after": averages(new.held_out)},
                "study": {"before": averages(in_use.study), "after": averages(new.study)},
            }
            if found.kept:
                unchanged(self.lab, state)
                self.lab.write_version(tried, state["version"])
            return (
                f"{tried['name']} was {'kept' if found.kept else 'rolled back'}. On the held-out tasks:\n"
                + "\n".join(f"- {reason}" for reason in found.reasons)
                + f"\n\nThe tasks you may study, before:\n{per_task(in_use.study)}\n"
                + f"\nWith {tried['name']}:\n{per_task(new.study)}"
            )

        def propose_recipe(why: str, recipe: str) -> str:
            if not state["verdict"]:
                raise ToolError("first propose a change and measure it; the recipe comes from what the round taught")
            text, name = ended_line(recipe), following(state["recipe"])
            check_text(why, text)
            decision = ask(
                "a new recipe",
                f"{name}\n\nWhy: {why}\n\n" + "\n".join(unified(state["recipe_text"], text, f"{name}.md")),
            )
            update["decisions"] = [*state["decisions"], {"about": "recipe", "changed": why, **decision}]
            if not decision["approved"]:
                return rejected(decision)
            (self.lab.root / "recipes" / f"{name}.md").write_text(text)
            update["new_recipe"], update["ended"] = {"name": name, "why": why, "text": text}, "finished"
            return f"Approved as {name}. The round is over."

        return improver_tools(self.known(state), propose_change, run_evaluation, propose_recipe)

    def refused(self, state: State, harness_toml: str, rules: str) -> list[str]:
        """Why a proposal goes back without reaching a person."""
        current = parse_config(state["settings"], env={})
        try:
            proposed = parse_config(harness_toml, env={})
        except ValidationError as exc:
            return [f"harness.toml: {problem}" for problem in problems(exc)]
        except ValueError as exc:
            return [f"harness.toml: {exc}"]
        if current == proposed and rules == state["rules"]:
            return ["it changes nothing"]
        reasons = refused_settings(current, proposed, parse_settings(state["limits"]))
        if "Budget" in current.harness.parts and "Budget" not in proposed.harness.parts:
            reasons.append('harness.parts: "Budget" has to stay, because it limits what a run costs')
        return reasons

    def measured(self, state: State, name: str, settings: str, rules: str) -> "Scores":
        config = parse_config(settings, env={})

        purse, found = self.purse(state), []
        wanted: list[tuple[Split, int]] = [(state["study"], 1), ("held-out", HELD_OUT_RUNS)]
        for n, (split, repeat) in enumerate(wanted):
            purse.fits(config, sum(self.bench.missing(config, rules, *later) for later in wanted[n:]))
            # an empty context, or LangGraph would make the graphs of the jobs a part of this one
            found.append(Context().run(self.bench.measure, name, config, rules, split, repeat, purse.check))
        return Scores(*found)

    def purse(self, state: State) -> Purse:
        return Purse(self.lab, parse_settings(state["limits"]).round)

    def known(self, state: State) -> Study:
        """All that the improver may know: of the held-out tasks only the averages."""
        config = parse_config(state["settings"], env={})
        study = [found.outcome for found in self.bench.found(config, state["rules"], state["study"], 1)]
        held_out = [found.outcome for found in self.bench.found(config, state["rules"], "held-out", HELD_OUT_RUNS)]
        if not held_out:
            raise RoundError("the code or the tasks were changed since the round began; end it with --stop")
        return Study(
            state["version"],
            state["settings"],
            state["rules"],
            f"{limits_text(parse_settings(state['limits']), config)}\n{self.money_text(state, config)}",
            per_task(study),
            Averages(**averages(held_out)),
            self.bench.failures(config, state["rules"], state["study"]),
            earlier(self.lab.past()),
        )

    def money_text(self, state: State, config: Config) -> str:
        purse, splits = self.purse(state), self.lab.suite.splits()
        runs = len(splits[state["study"]]) + HELD_OUT_RUNS * len(splits["held-out"])
        estimate = purse.estimate(config, runs)
        cost = "unknown" if estimate is None else f"about {purse.show(estimate)} with the worker's model of now"
        return f"Left of the round's limit: {purse.show(purse.left())}. Measuring a new version: {cost}"

    def trace(self, event: str, data: dict[str, Any]) -> None:
        Tracer(self.lab.round_folder()).emit(event, data)
        self.show(event, data)


@dataclass(frozen=True)
class Scores:
    study: list[Outcome]
    held_out: list[Outcome]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def parse_settings(text: str) -> ImproveSettings:
    return ImproveSettings.model_validate(tomllib.loads(text))


def messages(state: State) -> list[AnyMessage]:
    return cast(list[AnyMessage], messages_from_dict(state["messages"]))


def added(state: State, new: list[AnyMessage]) -> list[dict[str, Any]]:
    return [*state["messages"], *messages_to_dict(new)]


def out_of_replies() -> str:
    return f"stopped: the improver used its {MAX_REPLIES} replies"


def ask(what: str, text: str) -> dict[str, Any]:
    """A person's answer. The first time it stops the graph, which starts the step again once there is one."""
    answer: dict[str, Any] = interrupt({"what": what, "text": text})
    return answer


def rejected(decision: dict[str, Any]) -> str:
    return f"Rejected by a person: {decision['reason']}"


def ended_line(text: str) -> str:
    return f"{text.strip()}\n" if text.strip() else ""


def check_text(*texts: str) -> None:
    """A person decides by what the terminal shows, so nothing in it may be hidden."""
    if any(not (char.isprintable() or char in "\n\t") for text in texts for char in text):
        raise ToolError("use only printable characters, with line breaks and tabs")


def unified(old: str, new: str, name: str) -> list[str]:
    return list(unified_diff(old.splitlines(), new.splitlines(), f"now/{name}", f"proposed/{name}", lineterm=""))


def averages(outcomes: list[Outcome]) -> dict[str, float | None]:
    return {name: average(outcomes, measure) for name, measure in RULED.items()}


def per_task(outcomes: list[Outcome]) -> str:
    def value(outcome: Outcome, measure: str) -> str:
        found = MEASURES[measure].of(outcome)
        return "unknown cost" if found is None else MEASURES[measure].show(found)

    return "\n".join(
        f"- {o.task} ({o.kind}): {'passed' if o.passed else 'failed'}, {value(o, 'dollars')}, {value(o, 'minutes')}"
        + (f", judge {o.grade}" if o.grade else "")
        for o in outcomes
    )


def limits_text(limits: ImproveSettings, config: Config) -> str:
    tables = {
        "Objectives, the least to reach on held-out tasks": limits.objectives.model_dump(),
        "Noise, by more than which one measure has to get better": limits.noise.model_dump(),
        "Tolerance, by more than which none may get worse": limits.tolerance.model_dump(),
    }
    lines = [
        f"{title}: {', '.join(f'{name} {value:g}' for name, value in table.items())}" for title, table in tables.items()
    ]
    roles, models = ", ".join(limits.round.allowed_models) or "none", ", ".join(config.prices) or "none"
    return "\n".join([*lines, f"Roles whose model may change: {roles}; to one of: {models}"])


def earlier(records: list[dict[str, Any]]) -> str:
    """What earlier rounds tried, newest first, from their records. These hold only averages of held-out tasks."""
    texts = []
    for record in reversed(records):
        lines = [f"## {record['round']}, with recipe {record['recipe']}: {record['ended']}"]
        if tried := record["tried"]:
            lines.append(f"{tried['name']}, based on {record['version']}: {tried['changed']} Why: {tried['why']}")
        if found := record["verdict"]:
            lines += [f"Verdict: {'kept' if found['kept'] else 'rolled back'}", *(f"- {r}" for r in found["reasons"])]
        lines += [
            f"Rejected {d['about']}: {d['changed']} Reason: {d['reason']}"
            for d in record["decisions"]
            if not d["approved"]
        ]
        texts.append("\n".join(lines))
    return "\n\n".join(texts) or "no earlier rounds"


def unchanged(lab: Lab, state: State) -> None:
    """The round compares with these files and may replace them, so nobody else may have changed them."""
    tried = state["tried"] or {}  # is in use already if it was kept
    for path, text, new in (
        (lab.settings, state["settings"], tried.get("harness_toml")),
        (lab.rules, state["rules"], tried.get("agents_md")),
    ):
        if path.read_text() not in {text, new}:
            raise RoundError(f"{path} was changed since the round began; change it back, or end the round with --stop")


def write_record(lab: Lab, state: State, purse: Purse) -> None:
    kept = {key: value for key, value in state.items() if key not in {"messages", "recipe_text"}}
    name, spent = lab.round_folder().name, {part: asdict(cost) for part, cost in purse.spent().items()}
    lab.write_record(name, {"round": name, **kept, "spent": spent, "finished": now()})


def round_graph(steps: Steps, checkpointer: SqliteSaver) -> CompiledStateGraph[State, None, State, State]:
    def after(state: State) -> str:
        if state["ended"]:
            return "record"
        last = state["messages"][-1]
        return "act" if last["type"] == "ai" and last["data"]["tool_calls"] else "think"

    graph = StateGraph(State)
    for step in (steps.begin, steps.baseline, steps.think, steps.act, steps.record):
        graph.add_node(step.__name__, step)
    graph.add_edge(START, "begin")
    graph.add_edge("begin", "baseline")
    graph.add_conditional_edges("baseline", lambda state: "record" if state["ended"] else "think", ["think", "record"])
    graph.add_conditional_edges("think", after, ["act", "think", "record"])
    graph.add_conditional_edges("act", after, ["think", "record"])
    graph.add_edge("record", END)
    return graph.compile(checkpointer)


@dataclass(frozen=True)
class Status:
    """Where a round stands."""

    round: str
    state: State
    waiting: dict[str, str] | None
    """The proposal that waits for a person."""
    spent: dict[str, Cost]


def checkpoint(lab: Lab) -> Path:
    return lab.round_folder() / "checkpoint.sqlite"


def status(steps: Steps) -> Status | None:
    """The round in progress, if there is one."""
    if not checkpoint(steps.lab).exists():
        return None
    with open_checkpoint(checkpoint(steps.lab)) as checkpointer:
        return _status(steps, round_graph(steps, checkpointer))


def _status(steps: Steps, graph: CompiledStateGraph[State, None, State, State]) -> Status | None:
    saved = graph.get_state(THREAD)
    if "started" not in saved.values:
        return None
    waiting = saved.interrupts[0].value if saved.interrupts else None
    state = cast(State, saved.values)
    return Status(steps.lab.round_folder().name, state, waiting, steps.purse(state).spent())


def go_on(steps: Steps, decision: Decision | None = None) -> Status:
    """Work on the round in progress, or on a new one, until it waits for a person or is over."""
    file = checkpoint(steps.lab)
    file.parent.mkdir(parents=True, exist_ok=True)
    with open_checkpoint(file) as checkpointer:
        graph = round_graph(steps, checkpointer)
        found = _status(steps, graph)
        if decision and not (found and found.waiting):
            raise RoundError("no proposal waits for a decision")
        if found and found.waiting and not decision:
            return found
        if found:
            unchanged(steps.lab, found.state)
        given = Command[Any](resume={**asdict(decision), "when": now()}) if decision else None
        # "sync": a step starts only once the end of the one before is saved
        graph.invoke(given if found else {"ended": ""}, THREAD, durability="sync")
        after = _status(steps, graph)
        assert after
        return replace(after, round=file.parent.name)


def stop(steps: Steps) -> Status:
    """End the round where it is. A version without a verdict changes nothing."""
    if not (found := status(steps)):
        raise RoundError("there is no round in progress")
    write_record(steps.lab, {**found.state, "ended": "stopped by a person"}, steps.purse(found.state))
    return found

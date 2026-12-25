"""Which candidates join the hard tasks: those that a strong model without the harness fails in most runs."""

import shutil
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from harness.grading import HELD_OUT, Split, Suite, broken_rule
from harness.results import Outcome
from harness.task import TaskSpec
from harness.tools.shell import Runner

Place = Literal["eval", "held-out"]
SPEC_FOLDERS, ANSWER_FOLDERS = ("tasks", "origins"), ("graders", "solutions", "setups")
TINY = 5
HEADER = "| Task | Kind | Model | Harness | Runs | Passed | Stopped early | Outcome | Date |"


@dataclass(frozen=True)
class Calibration:
    task: str
    runs: int
    passed: int
    stopped: int
    """Runs that a limit or a crash ended without a pass. They say nothing about the task."""

    @property
    def hard(self) -> bool:
        return 2 * (self.runs - self.passed - self.stopped) > self.runs


def calibrations(outcomes: list[Outcome], runs: int) -> list[Calibration]:
    """One for each task that has all of its runs: a stopped eval says nothing about the others."""
    by_task = {task: [o for o in outcomes if o.task == task] for task in dict.fromkeys(o.task for o in outcomes)}
    return [
        Calibration(task, runs, sum(o.passed for o in found), sum(not o.passed and not o.finished for o in found))
        for task, found in by_task.items()
        if len(found) == runs
    ]


def unusable(
    candidates: Suite, tasks: Iterable[TaskSpec], hard: Suite, runner: Runner, scratch: Path
) -> dict[str, str]:
    """Why a candidate cannot join, whatever a model does with it. Found out before a model costs anything."""
    taken = {task.id for task in hard.tasks()}
    return {
        task.id: "there is a hard task with this id already" if task.id in taken else problem
        for task in tasks
        if (problem := _problem(candidates, task, runner, scratch / task.id)) or task.id in taken
    }


def _problem(candidates: Suite, task: TaskSpec, runner: Runner, scratch: Path) -> str:
    if not (candidates.root / "tasks" / f"{task.id}.toml").exists():
        return f"its file has to be tasks/{task.id}.toml"
    try:
        kind_of(candidates, task.id)
        if task.kind == "code":
            return broken_rule(candidates, task, runner, scratch)
        return "" if candidates.research_grader(task.id).facts else "its grader has no facts"
    except (OSError, ValueError) as exc:  # a missing file, or one that cannot be used
        return str(exc)


def kind_of(suite: Suite, task_id: str) -> str:
    """The kind of hard task, from its file in `origins/`."""
    path = suite.origin(task_id)
    if not (kind := tomllib.loads(path.read_text()).get("kind")):
        raise ValueError(f"{path.name} in origins/ names no kind")
    return str(kind)


def admit(task_id: str, candidates: Suite, hard: Suite, place: Place) -> None:
    """Copy the task into the hard suite and name it in the split."""
    answers = hard.root / HELD_OUT if place == HELD_OUT else hard.root
    for folder in (*SPEC_FOLDERS, *ANSWER_FOLDERS):
        for file in (candidates.root / folder).glob(f"{task_id}.*"):
            target = (answers if folder in ANSWER_FOLDERS else hard.root) / folder / file.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
    splits = hard.splits()
    splits[place].append(task_id)
    if place == "eval" and len(splits["tiny"]) < TINY:
        splits["tiny"].append(task_id)
    write_splits(hard, splits)


def write_splits(suite: Suite, splits: dict[Split, list[str]]) -> None:
    """Keeps the comment at the top."""
    path = suite.root / "splits.toml"
    comment = [line for line in path.read_text().splitlines() if line.startswith("#")]
    tables = [
        f"{name} = [\n{''.join(f'  "{task}",\n' for task in tasks)}]" if tasks else f"{name} = []"
        for name, tasks in splits.items()
    ]
    path.write_text("\n".join([*comment, *tables]) + "\n")


def record(data: Path, found: Calibration, outcome: str, kind: str, meta: dict[str, Any]) -> None:
    """Add the task to the table in `DATA.md`, whether it was admitted or not."""
    day = datetime.now().strftime("%Y-%m-%d")
    cells = [found.task, kind, meta["model"], meta["harness"], found.runs, found.passed, found.stopped, outcome, day]
    row = f"| {' | '.join(str(cell) for cell in cells)} |"
    lines = data.read_text().rstrip("\n").split("\n")
    if HEADER not in lines:
        lines += ["", "### Calibration", "", HEADER, "|" + "---|" * len(cells)]
    end = lines.index(HEADER)
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    data.write_text("\n".join([*lines[:end], row, *lines[end:]]) + "\n")


def settle(
    outcomes: list[Outcome],
    runs: int,
    candidates: Suite,
    hard: Suite,
    place: Place,
    data: Path,
    meta: dict[str, Any],
    report: Callable[[Calibration, str], None],
) -> None:
    """Admit every candidate that proved hard, and record what was found for each."""
    for found in calibrations(outcomes, runs):
        if found.hard:
            admit(found.task, candidates, hard, place)
        outcome = f"admitted to {place}" if found.hard else "not admitted"
        record(data, found, outcome, kind_of(candidates, found.task), meta)
        report(found, outcome)

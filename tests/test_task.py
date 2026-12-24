from pathlib import Path

import pytest

from harness.parts.citations import FORMAT_HELP
from harness.task import SpecError, TaskSpec, load_task, task_prompt


def test_task_spec(tmp_path: Path) -> None:
    path = tmp_path / "t.toml"
    path.write_text('id = "add-slugify"\ngoal = "Add a slugify function"\nacceptance = ["tests pass"]\n')
    spec = load_task(path)
    assert task_prompt(spec) == "Task: Add a slugify function\n\nDone when:\n- tests pass"


def test_research_tasks_name_the_answer_format() -> None:
    spec = TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])
    assert task_prompt(spec) == f"Task: Who was Ada Lovelace?\n\nDone when:\n- cited answer\n\n{FORMAT_HELP}"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ('id = "Bad Id"\ngoal = "Add a slugify function"\nacceptance = ["x"]', "id"),
        ('id = "ok"\ngoal = "Add a slugify function"\nacceptance = []', "acceptance"),
        ('id = "ok"\ngoal = "Add a slugify"\nacceptance = ["x"]\nextra = 1', "extra"),
        ("id = ", "cannot read"),
    ],
)
def test_invalid_specs_fail_clearly(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "t.toml"
    path.write_text(content)
    with pytest.raises(SpecError, match=message):
        load_task(path)

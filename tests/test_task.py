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


FEATURE = '\n[[features]]\nid = "{}"\ngoal = "Add this part"\nacceptance = ["it is there"]\n'
JOB = 'id = "job"\ngoal = "Add everything"\nacceptance = ["all parts are there"]\n'


def test_a_job_is_worked_on_feature_by_feature(tmp_path: Path) -> None:
    path = tmp_path / "job.toml"
    path.write_text(JOB + FEATURE.format("one") + FEATURE.format("two"))
    assert [step.id for step in load_task(path).steps] == ["one", "two"]
    path.write_text(JOB)
    assert [step.id for step in load_task(path).steps] == ["job"]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (JOB + 2 * FEATURE.format("one"), 'two features are named "one"'),
        (JOB + FEATURE.format("one") + 'kind = "research"\n', "code tasks"),
        (
            JOB
            + FEATURE.format("one")
            + '[[features.features]]\nid = "x"\ngoal = "Add this part"\nacceptance = ["x"]\n',
            "no features of its own",
        ),
    ],
)
def test_impossible_jobs_are_refused(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "job.toml"
    path.write_text(content)
    with pytest.raises(SpecError, match=message):
        load_task(path)

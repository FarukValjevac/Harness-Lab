import pytest
from langchain_core.exceptions import ModelError

from harness.model import FakeModel, call, say


def test_fake_model_replays_and_records() -> None:
    fake = FakeModel([call("read_file", path="a.py"), say("done")])
    assert fake.invoke("go").tool_calls[0]["args"] == {"path": "a.py"}
    assert fake.invoke("on").content == "done"
    assert fake.calls[0][0]["content"] == "go"
    with pytest.raises(ModelError, match="exhausted"):
        fake.invoke("on")

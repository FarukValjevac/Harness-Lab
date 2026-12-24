import pytest
from langchain_core.messages import AIMessage
from langchain_core.messages.tool import invalid_tool_call, tool_call

from harness.repair import argument_error, repaired


def repair(message: AIMessage) -> AIMessage:
    return repaired(message, {"read_file"})


def with_arguments(arguments: str) -> AIMessage:
    """A reply whose arguments LangChain could not read."""
    return AIMessage("", invalid_tool_calls=[invalid_tool_call(name="read_file", args=arguments, id="c1")])


def test_malformed_arguments_become_an_error_not_a_crash() -> None:
    reply = repair(with_arguments("{path: a.py"))
    call = reply.tool_calls[0]
    assert str(argument_error(reply, call)).startswith("arguments are not valid JSON")
    assert call["args"] == {} and not reply.invalid_tool_calls


def test_tool_call_written_as_json_text_is_recovered() -> None:
    reply = repair(AIMessage('```json\n{"name": "read_file", "arguments": {"path": "a.py"}}\n```'))
    assert reply.tool_calls[0]["args"] == {"path": "a.py"}
    assert reply.content == ""


def test_a_call_written_as_text_needs_an_object_as_arguments() -> None:
    reply = repair(AIMessage('{"name": "read_file", "arguments": ["a.py"]}'))
    assert argument_error(reply, reply.tool_calls[0]) == "arguments must be a JSON object"


def test_plain_json_answer_is_not_mistaken_for_a_tool_call() -> None:
    reply = repair(AIMessage('{"name": "Ada"}'))
    assert reply.tool_calls == [] and reply.content == '{"name": "Ada"}'


def test_tool_call_json_with_raw_newlines_and_escaped_quotes_is_recovered() -> None:
    escaped_quote = "\\'"  # backslash + quote, as small models write it
    content = (
        '```json\n{"name": "read_file", "arguments": {"path": "a'
        + escaped_quote
        + 's.py", "note": "line1\nline2"}}\n```'
    )
    assert repair(AIMessage(content)).tool_calls[0]["args"] == {"path": "a's.py", "note": "line1\nline2"}


def test_broken_tool_call_for_a_known_tool_becomes_an_error() -> None:
    reply = repair(AIMessage('{"name": "read_file", "arguments": {"path": }}'))
    assert reply.tool_calls[0]["name"] == "read_file"
    assert "not valid JSON" in str(argument_error(reply, reply.tool_calls[0]))


@pytest.mark.parametrize("missing", [None, ""])
def test_calls_without_an_id_get_one_each(missing: str | None) -> None:
    calls = [tool_call(name="read_file", args={}, id=missing) for _ in range(2)]
    assert [c["id"] for c in repair(AIMessage("", tool_calls=calls)).tool_calls] == ["call_0", "call_1"]

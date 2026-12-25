"""LangChain's client of each provider, made patient. Importing this loads every provider's SDK, so only
`models.chat_model` does, when it builds a model."""

import email.utils
import json
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from langchain_anthropic import ChatAnthropic
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.exceptions import ModelAPIError, ModelConnectionError, ModelError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.tool import invalid_tool_call
from langchain_core.outputs import ChatResult
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, SecretStr

from harness.models import RateLimited, Unavailable
from harness.trace import redact

RETRIES = 2
RATE_LIMIT_RETRIES = 5
RATE_LIMIT_BACKOFF_S = 5.0
"""Without a Retry-After header, a 429 waits 5, 10, 20, 40, 80 seconds before giving up."""
MAX_ERROR_CHARS = 300
WHAT_TO_CHECK = {
    401: "check the API key",
    402: "check the credit of the account",
    403: "check what the API key may use and whether the provider refused the content of the request",
    404: "check `model` and `base_url`",
}
"""HTTP errors that every call would get, whatever it asks. Only a 403 may also be about the content: OpenRouter sends
both with the same code, and only the wording of the message differs."""
OUT_OF_CREDIT = ("credit balance is too low", "api usage limits")
"""How Anthropic says, as an HTTP 400, that the credits or a spend limit of the account are used up."""


def retry_after(headers: Mapping[str, str], now: Callable[[], float] = time.time) -> float | None:
    """Seconds the server asks to wait, from a Retry-After header in seconds or as an HTTP date."""
    value = headers.get("retry-after", "").strip()
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - now())


class Patient(BaseChatModel):
    """Waits out rate limits and short failures; every other failure is raised as a `ModelError`.

    One that has nothing to do with the call is an `Unavailable`, which says what to check.

    It sits in the model and not in the agent, because the reviewer, handoff notes and `harness ping` need it too.
    LangChain's `ModelRetryMiddleware` also ignores how long a provider asks to wait.
    """

    endpoint: str
    key: SecretStr
    """The configured API key, which a provider may quote in an error."""
    max_wait_s: float
    free: bool = False
    """Runs on this machine: no call costs anything."""

    def _error_text(self, exc: Exception) -> str:
        key = self.key.get_secret_value()
        text: str = redact(str(exc), [key] if key else [])  # before the cut, which could leave half a key
        return text[:MAX_ERROR_CHARS]

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        attempt = rate_limited = 0
        while True:
            try:
                return super()._generate(messages, stop, run_manager, **kwargs)  # type: ignore[safe-super]
            except Exception as exc:  # the clients raise many types, also for an answer they cannot read
                status = getattr(exc, "status_code", 0)
                if status == 400 and any(words in str(exc).lower() for words in OUT_OF_CREDIT):
                    status = 402
                asked = retry_after(getattr(getattr(exc, "response", None), "headers", {}))
                if status == 429:  # rate limited: wait as long as the provider asks, within limits
                    wait = asked or RATE_LIMIT_BACKOFF_S * 2**rate_limited
                    if wait > self.max_wait_s:
                        raise RateLimited(
                            f"rate limit: asked to wait {wait:.0f}s, over max_wait_s ({self.max_wait_s:.0f})"
                        ) from exc
                    if rate_limited >= RATE_LIMIT_RETRIES:
                        raise RateLimited(
                            f"rate limit: still limited after {rate_limited} retries ({self._error_text(exc)})"
                        ) from exc
                    rate_limited += 1
                else:
                    error: ModelError
                    if status >= 500:
                        error = ModelAPIError(f"HTTP {status}: {self._error_text(exc)}")
                        wait = min(asked or 2.0**attempt, self.max_wait_s)
                    elif isinstance(exc, ModelTimeoutError):  # may be the size of the task
                        error, wait = ModelTimeoutError(f"no answer in time from {self.endpoint}"), 2.0**attempt
                    elif isinstance(exc, ModelConnectionError):
                        text = f"cannot reach {self.endpoint}: {self._error_text(exc)}"
                        error, wait = Unavailable(f"{text}; check that it runs and `base_url` is right"), 2.0**attempt
                    elif status in WHAT_TO_CHECK:
                        raise Unavailable(f"HTTP {status}: {self._error_text(exc)}; {WHAT_TO_CHECK[status]}") from exc
                    elif status >= 400:
                        raise ModelError(f"HTTP {status}: {self._error_text(exc)}") from exc
                    else:
                        raise ModelError(f"unexpected response: {type(exc).__name__}: {self._error_text(exc)}") from exc
                    if attempt >= RETRIES:
                        raise error from exc
                    attempt += 1
            time.sleep(wait)
            if self.rate_limiter:
                self.rate_limiter.acquire(blocking=True)


class PatientAnthropic(Patient, ChatAnthropic):
    """Claude, through Anthropic's own API."""

    def _generate(self, *args: Any, **kwargs: Any) -> ChatResult:
        """A refused request comes back as a reply, often an empty one. Asking on would only be refused again."""
        result = super()._generate(*args, **kwargs)
        if result.generations[0].message.response_metadata.get("stop_reason") == "refusal":
            raise ModelError("the model refused the request")
        return result


class PatientOpenAI(Patient, ChatOpenAI):
    """Every other provider. Ollama too: its own client drops defaults and limits from the tools it describes,
    and a small model then calls them wrong."""

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Any:
        return super().bind_tools([described(tool) for tool in tools], **kwargs)

    def _create_chat_result(self, response: Any, generation_info: dict[str, Any] | None = None) -> ChatResult:
        """Arguments that are no JSON object end the run or get lost; as an invalid call the agent reads the error."""
        invalid = []
        for choice in getattr(response, "choices", None) or []:
            for call in list(choice.message.tool_calls or []):
                function = call.function
                if function.arguments and not isinstance(function.arguments, str):
                    function.arguments = json.dumps(function.arguments)
                if _is_no_object(function.arguments):
                    choice.message.tool_calls.remove(call)
                    invalid.append(invalid_tool_call(name=function.name, args=function.arguments, id=call.id))
        result = super()._create_chat_result(response, generation_info)
        if invalid:
            message = result.generations[0].message
            assert isinstance(message, AIMessage)
            message.invalid_tool_calls += invalid
        return result


def described(tool: Any) -> Any:
    """A tool with the whole JSON schema of its arguments, as version 1 sent it. LangChain drops the fields' titles."""
    args = getattr(tool, "tool_call_schema", None)
    if not (isinstance(args, type) and issubclass(args, BaseModel)):
        return tool
    parameters = {key: value for key, value in args.model_json_schema().items() if key not in ("title", "description")}
    return {"name": tool.name, "description": tool.description, "parameters": parameters}


def _is_no_object(arguments: str | None) -> bool:
    """Whether arguments are JSON, but not of an object. Text that is no JSON is left to LangChain."""
    try:
        return bool(arguments) and not isinstance(json.loads(arguments or "", strict=False), dict)
    except json.JSONDecodeError:
        return False

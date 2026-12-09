"""The tool calling loop: ask -> run the tools -> send results back -> answer.

It knows nothing about the terminal. The UI passes callbacks to show text and tool calls,
which keeps this logic testable with a fake LLM.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from openai import APIError

from cli_assistant.llm import complete
from cli_assistant.tools import TOOLS, run_tool

MAX_ROUNDS = 3  # maximum tool rounds per user question
MAX_ATTEMPTS = 2  # a cut-off or failed answer is retried once
TOO_MANY_STEPS = "I needed too many steps; please rephrase the question."
# "stop" is a normal end; OpenAI ends a tool call with "tool_calls" (Gemini sends "stop").
# Anything else ("length", "content_filter"...) or no finish_reason means the answer is cut.
COMPLETE_FINISH_REASONS = {"stop", "tool_calls"}


class IncompleteAnswerError(RuntimeError):
    """The model did not give a complete answer, even after retrying."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text, exactly as the model sent it
    # Provider-specific data that must be sent back untouched. Gemini puts its
    # `thought_signature` here; without it the next request fails with a 400.
    extra_content: dict[str, Any] | None = None


@dataclass
class AssistantTurn:
    """What the model returned in one call: text, tool calls, or both."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    # Why the model stopped. None means the stream closed before saying it was done.
    finish_reason: str | None = "stop"

    def to_message(self) -> dict[str, Any]:
        """The assistant message to store in the history (with its tool calls, if any)."""
        message: dict[str, Any] = {"role": "assistant", "content": self.text or None}
        if self.tool_calls:
            message["tool_calls"] = [_tool_call_message(call) for call in self.tool_calls]
        return message


def _tool_call_message(call: ToolCall) -> dict[str, Any]:
    message: dict[str, Any] = {
        "id": call.id,
        "type": "function",
        "function": {"name": call.name, "arguments": call.arguments},
    }
    if call.extra_content:
        message["extra_content"] = call.extra_content
    return message


def _extra_content(obj: Any) -> dict[str, Any] | None:
    """Fields the SDK does not know about (like Gemini's extra_content) live in model_extra."""
    return (getattr(obj, "model_extra", None) or {}).get("extra_content")


def turn_from_message(message: Any) -> AssistantTurn:
    """Build a turn from a normal (non-streaming) response message."""
    calls = [
        ToolCall(
            id=c.id,
            name=c.function.name,
            arguments=c.function.arguments or "",
            extra_content=_extra_content(c),
        )
        for c in (message.tool_calls or [])
    ]
    return AssistantTurn(text=message.content or "", tool_calls=calls)


def turn_from_response(response: Any) -> AssistantTurn:
    """Build a turn from a whole non-streaming response, keeping why the model stopped."""
    choice = response.choices[0]
    turn = turn_from_message(choice.message)
    turn.finish_reason = choice.finish_reason
    return turn


def turn_from_stream(chunks: Iterable[Any], on_text: Callable[[str], None]) -> AssistantTurn:
    """Read a stream: print text as it arrives and put tool calls back together.

    In streaming, a tool call arrives in pieces: the first piece usually has the id and the
    name, and the following ones add pieces of the JSON arguments. OpenAI says which call each
    piece belongs to with `index`; Gemini sends `index=None` and one complete call per piece,
    so then we group by `id`. A piece with neither continues the previous call.

    The last chunk carries `finish_reason`. If the stream ends without one, the connection
    was closed before the answer was finished, and `finish_reason` stays None.
    """
    text = ""
    finish_reason: str | None = None
    partial: dict[int | str, ToolCall] = {}  # insertion order = order of the calls
    last_key: int | str = 0
    for chunk in chunks:
        if not chunk.choices:
            continue
        choice = chunk.choices[0]
        finish_reason = getattr(choice, "finish_reason", None) or finish_reason
        delta = choice.delta
        if delta.content:
            text += delta.content
            on_text(delta.content)
        for piece in delta.tool_calls or []:
            if piece.index is not None:
                key: int | str = piece.index
            else:
                key = piece.id or last_key
            last_key = key
            call = partial.setdefault(key, ToolCall(id="", name="", arguments=""))
            if extra := _extra_content(piece):
                call.extra_content = extra
            if piece.id:
                call.id = piece.id
            if piece.function and piece.function.name:
                call.name += piece.function.name
            if piece.function and piece.function.arguments:
                call.arguments += piece.function.arguments
    return AssistantTurn(text=text, tool_calls=list(partial.values()), finish_reason=finish_reason)


def _ask(
    history: list[dict[str, Any]],
    stream: bool,
    on_text: Callable[[str], None],
    on_retry: Callable[[str], None],
) -> AssistantTurn:
    """One model call that returns only a complete turn, retrying once if it is not.

    Two ways an answer can fail half-way: the SDK raises while the stream is being read
    (timeout, dropped connection, an error event), or the stream ends early. Either way the
    partial turn is thrown away, so nothing incomplete reaches the history.
    """
    problem = ""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = complete(history, tools=TOOLS, stream=stream)
            turn = turn_from_stream(response, on_text) if stream else turn_from_response(response)
        except APIError as error:
            problem = f"the model call failed ({type(error).__name__})"
        else:
            if turn.finish_reason in COMPLETE_FINISH_REASONS:
                return turn
            reason = turn.finish_reason or "the stream closed before the end"
            problem = f"the answer was cut off ({reason})"
        if attempt < MAX_ATTEMPTS:
            on_retry(problem)
    raise IncompleteAnswerError(f"No complete answer: {problem}. Please ask again.")


def respond(
    history: list[dict[str, Any]],
    stream: bool = True,
    on_text: Callable[[str], None] = lambda _text: None,
    on_tool: Callable[[ToolCall], None] = lambda _call: None,
    on_retry: Callable[[str], None] = lambda _problem: None,
) -> str:
    """Answer the last user message, using tools when the model asks for them.

    Mutates `history`: it appends the assistant messages and the tool results, because the
    model has no memory and needs to see what it asked for and what it got back. Raises
    IncompleteAnswerError (a RuntimeError) if a call fails twice; the caller then drops the
    whole turn.
    """
    for _ in range(MAX_ROUNDS):
        turn = _ask(history, stream, on_text, on_retry)
        if not stream and turn.text and not turn.tool_calls:
            on_text(turn.text)

        history.append(turn.to_message())
        if not turn.tool_calls:
            return turn.text

        for call in turn.tool_calls:
            on_tool(call)
            result = run_tool(call.name, call.arguments)
            history.append({"role": "tool", "tool_call_id": call.id, "content": result})
    return TOO_MANY_STEPS

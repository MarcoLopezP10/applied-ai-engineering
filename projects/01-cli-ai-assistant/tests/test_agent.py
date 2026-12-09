"""Tests for the tool calling loop with a fake LLM: no API key, no network, no cost."""

from collections.abc import Iterator
from types import SimpleNamespace as NS
from typing import Any

import httpx2
import pytest
from openai import APIConnectionError, APITimeoutError

from cli_assistant import agent
from cli_assistant.agent import (
    TOO_MANY_STEPS,
    IncompleteAnswerError,
    respond,
    turn_from_stream,
)


# ---------- helpers that imitate the shapes the OpenAI SDK returns ----------
def tool_call(call_id: str, name: str, arguments: str) -> NS:
    return NS(id=call_id, function=NS(name=name, arguments=arguments))


def response(
    content: str | None = None, tool_calls: list[NS] | None = None, finish_reason: str = "stop"
) -> NS:
    message = NS(content=content, tool_calls=tool_calls)
    return NS(choices=[NS(message=message, finish_reason=finish_reason)])


def chunk(
    content: str | None = None,
    tool_calls: list[NS] | None = None,
    finish_reason: str | None = None,
) -> NS:
    delta = NS(content=content, tool_calls=tool_calls)
    return NS(choices=[NS(delta=delta, finish_reason=finish_reason)])


def done(reason: str = "stop") -> NS:
    """The last chunk of a stream that finished normally."""
    return chunk(finish_reason=reason)


REQUEST = httpx2.Request("POST", "https://example.test/chat/completions")


def stream_then_raise(error: Exception, *pieces: str) -> Iterator[NS]:
    """A stream that sends some text and then fails, like a read timeout half-way."""
    for piece in pieces:
        yield chunk(piece)
    raise error


def delta_call(
    index: int, call_id: str | None = None, name: str | None = None, args: str | None = None
) -> NS:
    return NS(index=index, id=call_id, function=NS(name=name, arguments=args))


class FakeLLM:
    """Returns the scripted responses in order and records what it was sent."""

    def __init__(self, *responses: Any) -> None:
        self.responses = list(responses)
        self.calls: list[list[dict[str, Any]]] = []

    def __call__(
        self, messages: list[dict[str, Any]], tools: Any = None, stream: bool = False
    ) -> Any:
        self.calls.append([dict(m) for m in messages])  # copy: history keeps changing
        return self.responses.pop(0)


def install(monkeypatch: pytest.MonkeyPatch, fake: FakeLLM) -> FakeLLM:
    monkeypatch.setattr(agent, "complete", fake)
    return fake


def new_history(question: str) -> list[dict[str, Any]]:
    return [{"role": "system", "content": "sys"}, {"role": "user", "content": question}]


# ---------- non-streaming loop ----------
def test_answers_directly_without_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = install(monkeypatch, FakeLLM(response("4")))
    history = new_history("2+2?")

    assert respond(history, stream=False) == "4"
    assert len(fake.calls) == 1
    assert history[-1] == {"role": "assistant", "content": "4"}


def test_runs_tool_and_sends_result_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent, "run_tool", lambda name, args: "Wednesday 09/12/2026 18:03")
    fake = install(
        monkeypatch,
        FakeLLM(
            response(tool_calls=[tool_call("call_1", "current_time", "{}")]),
            response("It is 18:03."),
        ),
    )
    seen_tools: list[str] = []
    history = new_history("What time is it?")

    answer = respond(history, stream=False, on_tool=lambda call: seen_tools.append(call.name))

    assert answer == "It is 18:03."
    assert seen_tools == ["current_time"]
    # Order matters for the API: assistant message with tool_calls, then the tool result
    assert [m["role"] for m in history] == ["system", "user", "assistant", "tool", "assistant"]
    assert history[2]["tool_calls"][0]["id"] == "call_1"
    assert history[3] == {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": "Wednesday 09/12/2026 18:03",
    }
    # The second call to the model already includes the tool result
    assert fake.calls[1][-1]["role"] == "tool"


def test_stops_after_max_rounds(monkeypatch: pytest.MonkeyPatch) -> None:
    looping = [response(tool_calls=[tool_call(f"c{i}", "current_time", "{}")]) for i in range(5)]
    fake = install(monkeypatch, FakeLLM(*looping))

    assert respond(new_history("loop"), stream=False) == TOO_MANY_STEPS
    assert len(fake.calls) == agent.MAX_ROUNDS


# ---------- streaming ----------
def test_stream_prints_text_as_it_arrives() -> None:
    printed: list[str] = []
    turn = turn_from_stream(iter([chunk("Hel"), chunk("lo"), NS(choices=[])]), printed.append)

    assert printed == ["Hel", "lo"]
    assert turn.text == "Hello" and turn.tool_calls == []


def test_stream_rebuilds_tool_calls_from_pieces() -> None:
    chunks: Iterator[NS] = iter(
        [
            chunk(tool_calls=[delta_call(0, "call_a", "read_file", '{"pa')]),
            chunk(tool_calls=[delta_call(0, args='th": "notes.md"}')]),
            chunk(tool_calls=[delta_call(1, "call_b", "current_time", "{}")]),
        ]
    )
    turn = turn_from_stream(chunks, lambda _text: None)

    assert [(c.id, c.name, c.arguments) for c in turn.tool_calls] == [
        ("call_a", "read_file", '{"path": "notes.md"}'),
        ("call_b", "current_time", "{}"),
    ]


def test_streaming_loop_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent, "run_tool", lambda name, args: f"ran {name}")
    install(
        monkeypatch,
        FakeLLM(
            iter([chunk(tool_calls=[delta_call(0, "call_1", "current_time", "{}")]), done()]),
            iter([chunk("Done"), chunk("."), done()]),
        ),
    )
    printed: list[str] = []
    history = new_history("time?")

    assert respond(history, stream=True, on_text=printed.append) == "Done."
    assert "".join(printed) == "Done."
    assert history[3]["content"] == "ran current_time"


# ---------- Gemini specifics found in the real run ----------
SIGNATURE = {"google": {"thought_signature": "abc123"}}


def test_gemini_stream_without_index_keeps_calls_apart_and_signature() -> None:
    """Gemini streams index=None and one full call per piece; only the first has a signature."""
    first = NS(
        index=None,
        id="call_a",
        function=NS(name="read_file", arguments='{"path":"README.md"}'),
        model_extra={"extra_content": SIGNATURE},
    )
    second = NS(index=None, id="call_b", function=NS(name="current_time", arguments="{}"))
    turn = turn_from_stream(iter([chunk(tool_calls=[first]), chunk(tool_calls=[second])]), print)

    assert [(c.id, c.name) for c in turn.tool_calls] == [
        ("call_a", "read_file"),
        ("call_b", "current_time"),
    ]
    message = turn.to_message()
    assert message["tool_calls"][0]["extra_content"] == SIGNATURE
    assert "extra_content" not in message["tool_calls"][1]


def test_signature_goes_back_to_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the signature Gemini answers 400 'Function call is missing a thought_signature'."""
    monkeypatch.setattr(agent, "run_tool", lambda name, args: "13:40")
    signed = NS(
        id="call_1",
        function=NS(name="current_time", arguments="{}"),
        model_extra={"extra_content": SIGNATURE},
    )
    fake = install(monkeypatch, FakeLLM(response(tool_calls=[signed]), response("13:40")))

    respond(new_history("time?"), stream=False)

    sent_back = fake.calls[1][2]["tool_calls"][0]
    assert sent_back["extra_content"] == SIGNATURE


# ---------- answers that fail half-way: retried once, never saved incomplete ----------
def test_stream_without_finish_reason_is_marked_as_cut() -> None:
    assert turn_from_stream(iter([chunk("Half")]), lambda _t: None).finish_reason is None
    assert turn_from_stream(iter([chunk("All"), done()]), lambda _t: None).finish_reason == "stop"


def test_timeout_mid_stream_is_retried_once(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = install(
        monkeypatch,
        FakeLLM(
            stream_then_raise(APITimeoutError(request=REQUEST), "Tool cal"),
            iter([chunk("Tool calling is..."), done()]),
        ),
    )
    retries: list[str] = []
    history = new_history("What is tool calling?")

    answer = respond(history, stream=True, on_retry=retries.append)

    assert answer == "Tool calling is..."
    assert len(fake.calls) == 2
    assert len(retries) == 1 and "APITimeoutError" in retries[0]
    assert history[2:] == [{"role": "assistant", "content": "Tool calling is..."}]


def test_connection_error_twice_gives_a_clear_error_and_saves_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install(
        monkeypatch,
        FakeLLM(
            stream_then_raise(APIConnectionError(request=REQUEST), "Hel"),
            stream_then_raise(APIConnectionError(request=REQUEST)),
        ),
    )
    history = new_history("hello")

    with pytest.raises(IncompleteAnswerError, match="APIConnectionError"):
        respond(history, stream=True)
    assert [m["role"] for m in history] == ["system", "user"]


def test_stream_closed_early_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    install(
        monkeypatch,
        FakeLLM(
            iter([chunk("- This repository is a 48-week public build log tracking the")]),
            iter([chunk("- A 48-week build log."), done()]),
        ),
    )
    retries: list[str] = []
    history = new_history("Summarize README.md")

    assert respond(history, stream=True, on_retry=retries.append) == "- A 48-week build log."
    assert "closed before the end" in retries[0]
    assert history[-1]["content"] == "- A 48-week build log."


def test_answer_cut_twice_is_not_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    install(
        monkeypatch,
        FakeLLM(iter([chunk("I'")]), iter([chunk("I'm not"), done("length")])),
    )
    history = new_history("Read ../../.env")

    with pytest.raises(IncompleteAnswerError, match="cut off"):
        respond(history, stream=True)
    assert all(m["role"] != "assistant" for m in history)


def test_length_limit_without_streaming_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, FakeLLM(response("Half an", finish_reason="length"), response("Whole.")))
    printed: list[str] = []

    assert respond(new_history("q"), stream=False, on_text=printed.append) == "Whole."
    assert printed == ["Whole."]  # the cut answer is never shown


def test_openai_tool_calls_finish_reason_counts_as_complete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agent, "run_tool", lambda name, args: "13:40")
    fake = install(
        monkeypatch,
        FakeLLM(
            iter(
                [chunk(tool_calls=[delta_call(0, "c1", "current_time", "{}")]), done("tool_calls")]
            ),
            iter([chunk("13:40"), done()]),
        ),
    )

    assert respond(new_history("time?"), stream=True) == "13:40"
    assert len(fake.calls) == 2  # no retry

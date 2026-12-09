"""End-to-end tests of the `chat` command with a fake `respond`: no API, real files."""

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import httpx2
import pytest
from openai import APITimeoutError
from typer.testing import CliRunner

from cli_assistant import agent, main

runner = CliRunner()


def fake_respond(reply: str):
    def respond(history: list[dict[str, Any]], **_kwargs: Any) -> str:
        history.append({"role": "assistant", "content": reply})
        return reply

    return respond


def roles(path: Path) -> list[str]:
    return [m["role"] for m in json.loads(path.read_text(encoding="utf-8"))]


def test_missing_key_gives_a_clear_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(main.app, ["chat"], input="hi\n")
    assert result.exit_code == 1
    assert "GOOGLE_API_KEY" in result.output


def test_blank_key_gives_the_same_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    result = runner.invoke(main.app, ["chat"], input="hi\n")
    assert result.exit_code == 1
    assert "GOOGLE_API_KEY" in result.output
    assert "Traceback" not in result.output


def test_conversation_persists_between_sessions(
    isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "respond", fake_respond("Hola Marco"))
    runner.invoke(main.app, ["chat"], input="me llamo Marco\nexit\n")
    assert roles(isolated_settings) == ["system", "user", "assistant"]

    seen: list[list[dict[str, Any]]] = []

    def respond_and_record(history: list[dict[str, Any]], **_kwargs: Any) -> str:
        seen.append([dict(m) for m in history])
        history.append({"role": "assistant", "content": "Te llamas Marco"})
        return "Te llamas Marco"

    monkeypatch.setattr(main, "respond", respond_and_record)
    result = runner.invoke(main.app, ["chat"], input="¿cómo me llamo?\nexit\n")

    assert "resuming 2 messages" in result.output
    assert seen[0][1] == {"role": "user", "content": "me llamo Marco"}  # model sees old turn
    assert roles(isolated_settings) == ["system", "user", "assistant", "user", "assistant"]


def test_reset_starts_over(isolated_settings: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "respond", fake_respond("ok"))
    runner.invoke(main.app, ["chat"], input="first\nexit\n")
    result = runner.invoke(main.app, ["chat", "--reset"], input="second\nexit\n")

    assert "resuming" not in result.output
    saved = json.loads(isolated_settings.read_text(encoding="utf-8"))
    assert [m["content"] for m in saved if m["role"] == "user"] == ["second"]


def test_failed_turn_is_not_saved(isolated_settings: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(history: list[dict[str, Any]], **_kwargs: Any) -> str:
        history.append({"role": "assistant", "content": None, "tool_calls": []})  # half a round
        raise RuntimeError("No model is available right now")

    monkeypatch.setattr(main, "respond", broken)
    result = runner.invoke(main.app, ["chat"], input="hello\nexit\n")

    assert "No model is available" in result.output
    assert roles(isolated_settings) == ["system"]


def test_history_is_trimmed_before_asking(
    isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_HISTORY_MESSAGES", "2")
    monkeypatch.setattr(main, "respond", fake_respond("ok"))
    runner.invoke(main.app, ["chat"], input="one\ntwo\nthree\nexit\n")

    saved = json.loads(isolated_settings.read_text(encoding="utf-8"))
    assert [m.get("content") for m in saved] == [main.SYSTEM_PROMPT, "two", "ok", "three", "ok"]


def test_timeout_mid_stream_keeps_the_session_alive(
    isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real loop, fake model: two read timeouts on the first question, then a good answer."""
    request = httpx2.Request("POST", "https://example.test/chat/completions")

    def timed_out() -> Any:
        yield NS(choices=[NS(delta=NS(content="Hal", tool_calls=None), finish_reason=None)])
        raise APITimeoutError(request=request)

    def answer(text: str) -> Any:
        delta = NS(content=text, tool_calls=None)
        return iter([NS(choices=[NS(delta=delta, finish_reason="stop")])])

    streams = [timed_out(), timed_out(), answer("Fine.")]
    monkeypatch.setattr(agent, "complete", lambda *args, **kwargs: streams.pop(0))

    result = runner.invoke(main.app, ["chat"], input="first\nsecond\nexit\n")

    assert result.exit_code == 0
    assert "Traceback" not in result.output
    assert "Retrying once" in result.output
    assert "No complete answer" in result.output and "APITimeoutError" in result.output
    assert "Fine." in result.output  # the session went on
    saved = json.loads(isolated_settings.read_text(encoding="utf-8"))
    assert [m.get("content") for m in saved[1:]] == ["second", "Fine."]

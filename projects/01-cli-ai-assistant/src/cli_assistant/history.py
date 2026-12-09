"""Save and restore the conversation between sessions (a JSON file)."""

import json
from pathlib import Path
from typing import Any

Message = dict[str, Any]


def load(path: Path, system_prompt: str) -> list[Message]:
    """Return the saved conversation, always starting with the current system prompt.

    A missing or corrupt file starts a new conversation instead of crashing.
    """
    system: Message = {"role": "system", "content": system_prompt}
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return [system]
    if not isinstance(saved, list):
        return [system]
    # Drop any stored system message: the prompt in the code may have changed since
    messages = [m for m in saved if isinstance(m, dict) and m.get("role") != "system"]
    return [system, *messages]


def save(path: Path, history: list[Message]) -> None:
    """Write the conversation atomically: a crash mid-write never leaves a broken file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def clear(path: Path) -> None:
    path.unlink(missing_ok=True)


def trim(history: list[Message], max_messages: int) -> list[Message]:
    """Keep the system prompt plus at most `max_messages` recent messages.

    The cut always lands on a user message: starting in the middle of a tool round
    (an assistant tool call without its result, or a lone tool result) makes the API
    reject the whole request.
    """
    system, messages = history[:1], history[1:]
    if len(messages) <= max_messages:
        return history
    recent = messages[-max_messages:]
    for i, message in enumerate(recent):
        if message.get("role") == "user":
            return system + recent[i:]
    return system  # no user message in the window: start clean

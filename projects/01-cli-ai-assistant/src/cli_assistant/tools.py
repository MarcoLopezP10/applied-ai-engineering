"""Tools the model can ask to use.

TOOLS is what the model sees (JSON Schema). FUNCTIONS is what our code runs.
"""

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

MAX_FILE_CHARS = 8000


def current_time() -> str:
    """Current local date and time in ISO 8601, e.g. '2026-12-09 18:03 (Wednesday)'.

    Not '09/12/2026': the model may read it as September 12 (US order).
    """
    return datetime.now().strftime("%Y-%m-%d %H:%M (%A)")


def read_file_inside(base_dir: Path, path: str, max_chars: int = MAX_FILE_CHARS) -> str:
    """Read a text file, but only if it is inside base_dir.

    This is a guardrail: the model must never be able to read any file on the machine,
    e.g. '../../.env'. Errors are returned as text so the model can react to them.
    """
    base = base_dir.resolve()
    target = (base / path).resolve()  # resolve() collapses '..' and follows symlinks
    if not target.is_relative_to(base):
        return "Error: I can only read files inside the current directory."
    if not target.is_file():
        return f"Error: file not found: {path}"
    return target.read_text(encoding="utf-8", errors="replace")[:max_chars]


def read_file(path: str) -> str:
    """The tool the model calls. It only accepts `path`: the model cannot change the
    base directory or the size limit, because run_tool passes its arguments as-is."""
    return read_file_inside(Path.cwd(), path)


TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "current_time",
            "description": "Returns the current date and time on the user's computer.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Reads a text file from the current directory and returns its content "
                f"(at most {MAX_FILE_CHARS} characters). Use it when the user asks to "
                "summarize, explain or review a file."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path, e.g. practice/semana2/miniCRUD_API.py",
                    }
                },
                "required": ["path"],
            },
        },
    },
]

FUNCTIONS: dict[str, Callable[..., str]] = {
    "current_time": current_time,
    "read_file": read_file,
}


def run_tool(name: str, arguments_json: str | None) -> str:
    """Run the requested tool. Never raises: any problem goes back to the model as text."""
    if name not in FUNCTIONS:
        return f"Error: unknown tool {name}"
    try:
        arguments = json.loads(arguments_json or "{}")
        return str(FUNCTIONS[name](**arguments))
    except Exception as error:  # the model may send invalid JSON or wrong arguments
        return f"Error running {name}: {error}"

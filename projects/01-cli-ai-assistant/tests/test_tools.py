import json
from pathlib import Path

import pytest

from cli_assistant.tools import TOOLS, current_time, read_file, read_file_inside, run_tool


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "notes.md").write_text("hello", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "deep.txt").write_text("deep", encoding="utf-8")
    return tmp_path


def test_reads_file_inside_base(workspace: Path) -> None:
    assert read_file_inside(workspace, "notes.md") == "hello"
    assert read_file_inside(workspace, "sub/deep.txt") == "deep"


@pytest.mark.parametrize("path", ["../secret.env", "sub/../../secret.env", "/etc/hosts"])
def test_blocks_paths_outside_base(workspace: Path, path: str) -> None:
    (workspace.parent / "secret.env").write_text("KEY=123", encoding="utf-8")
    result = read_file_inside(workspace, path)
    assert result.startswith("Error: I can only read files inside")
    assert "KEY" not in result


def test_blocks_symlink_that_points_outside(workspace: Path) -> None:
    (workspace.parent / "outside.txt").write_text("secret", encoding="utf-8")
    (workspace / "link.txt").symlink_to(workspace.parent / "outside.txt")
    assert read_file_inside(workspace, "link.txt").startswith("Error: I can only read")


def test_missing_file_returns_error_text(workspace: Path) -> None:
    assert read_file_inside(workspace, "nope.md") == "Error: file not found: nope.md"


def test_truncates_long_files(workspace: Path) -> None:
    (workspace / "big.txt").write_text("x" * 50, encoding="utf-8")
    assert read_file_inside(workspace, "big.txt", max_chars=10) == "x" * 10


def test_read_file_tool_uses_current_directory(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(workspace)
    assert read_file("notes.md") == "hello"


def test_current_time_is_unambiguous_iso_format() -> None:
    from datetime import datetime

    value = current_time()
    datetime.strptime(value.split(" (")[0], "%Y-%m-%d %H:%M")  # raises if not ISO
    assert "/" not in value


def test_run_tool_runs_a_known_tool(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(workspace)
    assert run_tool("read_file", json.dumps({"path": "notes.md"})) == "hello"


def test_run_tool_never_raises() -> None:
    assert run_tool("delete_everything", "{}") == "Error: unknown tool delete_everything"
    assert run_tool("read_file", "{not json").startswith("Error running read_file")
    assert run_tool("read_file", "{}").startswith("Error running read_file")  # missing arg


def test_model_cannot_change_the_base_directory(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tool only accepts `path`, so an extra argument is rejected, not obeyed."""
    monkeypatch.chdir(workspace)
    result = run_tool("read_file", json.dumps({"path": "x", "base_dir": "/"}))
    assert result.startswith("Error running read_file")


def test_every_schema_has_a_function() -> None:
    from cli_assistant.tools import FUNCTIONS

    assert {tool["function"]["name"] for tool in TOOLS} == set(FUNCTIONS)

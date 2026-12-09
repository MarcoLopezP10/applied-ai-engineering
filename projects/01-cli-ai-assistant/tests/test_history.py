import json
from pathlib import Path

from cli_assistant.history import clear, load, save, trim

SYSTEM = {"role": "system", "content": "sys"}


def user(text: str) -> dict:
    return {"role": "user", "content": text}


def assistant(text: str) -> dict:
    return {"role": "assistant", "content": text}


def tool_round(call_id: str) -> list[dict]:
    return [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": "current_time", "arguments": "{}"},
                    "extra_content": {"google": {"thought_signature": "sig"}},
                }
            ],
        },
        {"role": "tool", "tool_call_id": call_id, "content": "13:00"},
    ]


# ---------- load / save / clear ----------
def test_load_without_file_starts_with_system_prompt(tmp_path: Path) -> None:
    assert load(tmp_path / "none.json", "sys") == [SYSTEM]


def test_save_and_load_roundtrip_keeps_tool_rounds_and_unicode(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "history.json"  # parent folder does not exist yet
    history = [SYSTEM, user("me llamo Marco ñ"), *tool_round("c1"), assistant("¡Hola!")]
    save(path, history)

    assert load(path, "sys") == history
    assert "ñ" in path.read_text(encoding="utf-8")  # ensure_ascii=False
    assert not path.with_suffix(".tmp").exists()  # atomic write cleaned up


def test_corrupt_file_starts_a_new_conversation(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    path.write_text("{ not json", encoding="utf-8")
    assert load(path, "sys") == [SYSTEM]
    path.write_text('{"a": 1}', encoding="utf-8")  # valid JSON, wrong shape
    assert load(path, "sys") == [SYSTEM]


def test_load_uses_the_current_system_prompt(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    save(path, [{"role": "system", "content": "old prompt"}, user("hi")])
    assert load(path, "new prompt") == [{"role": "system", "content": "new prompt"}, user("hi")]


def test_clear_removes_the_file_and_tolerates_missing(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    save(path, [SYSTEM])
    clear(path)
    clear(path)  # second time: nothing to delete, no error
    assert not path.exists()


# ---------- trim ----------
def test_trim_keeps_short_histories_untouched() -> None:
    history = [SYSTEM, user("a"), assistant("b")]
    assert trim(history, 10) == history


def test_trim_cuts_on_a_user_message() -> None:
    history = [SYSTEM, user("1"), assistant("1"), user("2"), assistant("2"), user("3")]
    # Last 4 would start at assistant("1"): it must move forward to user("2")
    assert trim(history, 4) == [SYSTEM, user("2"), assistant("2"), user("3")]


def test_trim_never_splits_a_tool_round() -> None:
    history = [SYSTEM, user("1"), *tool_round("c1"), assistant("1"), user("2"), assistant("2")]
    trimmed = trim(history, 4)  # last 4 would start at the lone tool result
    assert trimmed == [SYSTEM, user("2"), assistant("2")]
    assert all(m["role"] != "tool" for m in trimmed)


def test_trim_without_user_message_in_window_keeps_only_system() -> None:
    history = [SYSTEM, user("1"), *tool_round("c1"), *tool_round("c2")]
    assert trim(history, 3) == [SYSTEM]


def test_saved_file_is_plain_json(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    save(path, [SYSTEM, user("hi")])
    assert json.loads(path.read_text(encoding="utf-8"))[1] == user("hi")

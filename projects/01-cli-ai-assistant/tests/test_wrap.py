"""Streamed text must never be split inside a word, however the pieces arrive."""

import io
import random

from rich.console import Console

from cli_assistant.main import AnswerPrinter
from cli_assistant.wrap import WordWrapper

ANSWER = (
    "Tool calling is the capability of an AI model to generate structured outputs (like "
    "arguments) that invoke external functions, APIs, or tools to retrieve information."
)


def stream(text: str, seed: int) -> list[str]:
    """Cut text into random pieces, like a model stream does."""
    rng = random.Random(seed)
    pieces, i = [], 0
    while i < len(text):
        step = rng.randint(1, 9)
        pieces.append(text[i : i + step])
        i += step
    return pieces


def wrap_all(pieces: list[str], width: int, column: int = 0) -> str:
    wrapper = WordWrapper(width, column)
    return "".join(wrapper.feed(p) for p in pieces) + wrapper.flush()


def test_words_are_never_split_and_lines_fit() -> None:
    for seed in range(20):
        lines = wrap_all(stream(ANSWER, seed), width=30).split("\n")
        assert all(len(line) <= 30 for line in lines)
        assert " ".join(" ".join(lines).split()) == ANSWER  # same words, none cut


def test_first_line_counts_the_prefix() -> None:
    lines = wrap_all(stream(ANSWER, 1), width=30, column=len("Assistant: ")).split("\n")
    assert len("Assistant: " + lines[0]) <= 30


def test_newlines_and_indentation_are_kept() -> None:
    text = "Two points:\n  - first\n  - second"
    assert wrap_all(stream(text, 3), width=40) == text


def test_word_longer_than_the_line_is_printed_whole() -> None:
    long_word = "x" * 50
    assert wrap_all(["see ", long_word[:20], long_word[20:]], width=20) == "see \n" + long_word


def test_held_word_comes_out_on_flush() -> None:
    wrapper = WordWrapper(80)
    assert wrapper.feed("Hello wor") == "Hello "
    assert wrapper.flush() == "wor"


def test_printer_output_has_no_split_words() -> None:
    out = io.StringIO()
    printer = AnswerPrinter(Console(file=out, width=40, color_system=None))
    printer.start()
    for piece in stream(ANSWER, 7):
        printer.text(piece)
    printer.finish()

    lines = out.getvalue().split("\n")
    assert all(len(line) <= 40 for line in lines)
    assert " ".join(out.getvalue().removeprefix("Assistant: ").split()) == ANSWER

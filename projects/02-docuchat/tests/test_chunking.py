"""split_text (week 10) and split_sentences (week 14): the guides' tests, plus the edge
cases."""

import re

import pytest

from app.config import get_settings
from app.ingest import SENTENCE_END, split_page, split_sentences, split_text

# ---- the guide's 5 tests (names translated)


def test_empty_text_gives_no_chunks() -> None:
    assert split_text("", 100, 20) == []


def test_short_text_is_one_chunk() -> None:
    assert split_text("hola mundo", 100, 20) == ["hola mundo"]


def test_no_chunk_is_longer_than_size() -> None:
    text = "palabra " * 500
    assert all(len(chunk) <= 100 for chunk in split_text(text, 100, 20))


def test_consecutive_chunks_overlap() -> None:
    text = " ".join(f"p{i}" for i in range(300))
    chunks = split_text(text, 100, 30)
    last_word = chunks[0].split()[-1]
    assert last_word in chunks[1]


def test_words_are_not_split() -> None:
    text = "abcdefghij " * 50
    for chunk in split_text(text, 55, 10):
        assert all(word == "abcdefghij" for word in chunk.split())


# ---- edge cases


def test_whitespace_only_gives_no_chunks() -> None:
    assert split_text("   \n\t ", 100, 20) == []


def test_every_word_is_kept_in_order() -> None:
    words = [f"w{i}" for i in range(400)]  # all different, so repeats come from the overlap
    chunks = split_text(" ".join(words), 120, 30)
    first_seen = list(dict.fromkeys(word for chunk in chunks for word in chunk.split()))
    assert first_seen == words


def test_every_chunk_overlaps_the_next() -> None:
    text = " ".join(f"p{i}" for i in range(500))
    chunks = split_text(text, 100, 30)
    for current, following in zip(chunks, chunks[1:], strict=False):
        assert current.split()[-1] in following.split()


def test_zero_overlap_does_not_repeat_words() -> None:
    text = " ".join(f"p{i}" for i in range(300))
    chunks = split_text(text, 100, 0)
    words = [word for chunk in chunks for word in chunk.split()]
    assert words == text.split()


def test_word_longer_than_size_is_cut_but_progress_is_made() -> None:
    chunks = split_text("x" * 250, 100, 20)
    assert [len(chunk) for chunk in chunks] == [100, 100, 50]


def test_chunks_have_no_leading_or_trailing_spaces() -> None:
    for chunk in split_text("  uno   dos  tres " * 40, 50, 10):
        assert chunk == chunk.strip()


def test_guide_defaults_on_a_page_of_text() -> None:
    page = "La atención permite al modelo mirar otras palabras de la frase. " * 60
    chunks = split_text(page, 1000, 150)
    assert 4 <= len(chunks) <= 5
    assert all(len(chunk) <= 1000 for chunk in chunks)


@pytest.mark.parametrize(("size", "overlap"), [(100, 100), (100, 150), (0, 0), (100, -1)])
def test_invalid_sizes_are_rejected(size: int, overlap: int) -> None:
    with pytest.raises(ValueError):
        split_text("texto", size, overlap)


# ---- split_sentences: the week 14 guide's 3 tests (names translated)

TEXT = " ".join(f"Esta es la frase número {i}." for i in range(60))


def test_sentences_not_longer_than_size() -> None:
    assert all(len(chunk) <= 120 for chunk in split_sentences(TEXT, 120))


def test_sentences_are_not_cut() -> None:
    assert all(chunk.endswith(".") for chunk in split_sentences(TEXT, 120))


def test_sentences_overlap_by_one_sentence() -> None:
    chunks = split_sentences(TEXT, 120)
    for current, following in zip(chunks, chunks[1:], strict=False):
        last = re.split(r"(?<=[.!?])\s+", current)[-1]
        assert following.startswith(last)


# ---- split_sentences: edge cases


def sentences_of(chunks: list[str]) -> list[str]:
    return [s for chunk in chunks for s in SENTENCE_END.split(chunk)]


def test_sentences_empty_text_gives_no_chunks() -> None:
    assert split_sentences("", 100) == []
    assert split_sentences("   ", 100) == []


def test_sentences_short_text_is_one_chunk() -> None:
    assert split_sentences("Una frase. Otra frase.", 100) == ["Una frase. Otra frase."]


def test_sentences_keep_every_sentence_in_order() -> None:
    chunks = split_sentences(TEXT, 120)
    first_seen = list(dict.fromkeys(sentences_of(chunks)))
    assert first_seen == SENTENCE_END.split(TEXT)


def test_sentences_zero_overlap_repeats_nothing() -> None:
    chunks = split_sentences(TEXT, 120, overlap_sentences=0)
    assert sentences_of(chunks) == SENTENCE_END.split(TEXT)


def test_sentences_two_sentence_overlap() -> None:
    chunks = split_sentences(TEXT, 200, overlap_sentences=2)
    for current, following in zip(chunks, chunks[1:], strict=False):
        assert following.startswith(" ".join(SENTENCE_END.split(current)[-2:]))


def test_sentences_end_on_question_and_exclamation_marks() -> None:
    text = "¿Qué es? Es esto! Y punto. " * 10
    chunks = split_sentences(text, 40)
    assert all(chunk[-1] in ".!?" for chunk in chunks)


def test_sentence_longer_than_size_is_cut_by_characters() -> None:
    long = "palabra " * 40  # 320 characters, no full stop
    text = f"Corta. {long.strip()}. Otra corta."
    chunks = split_sentences(text, 100)
    assert all(len(chunk) <= 100 for chunk in chunks)
    assert chunks[0] == "Corta."  # closed before the long sentence
    assert chunks[-1] == "Otra corta."  # no overlap with a cut sentence
    assert len(chunks) == 6  # 1 + 4 pieces of the long sentence + 1


def test_overlap_is_dropped_when_it_leaves_no_room() -> None:
    a, b = "A" * 50 + ".", "B" * 50 + "."
    # a + b do not fit in 80, and neither does the overlap (a) + b: b starts clean.
    assert split_sentences(f"{a} {b}", 80) == [a, b]


@pytest.mark.parametrize(("size", "overlap"), [(0, 1), (100, -1)])
def test_sentences_invalid_arguments(size: int, overlap: int) -> None:
    with pytest.raises(ValueError, match="Need size"):
        split_sentences("Hola.", size, overlap)


# ---- split_page: the strategy comes from the settings


def test_split_page_uses_sentences_by_default() -> None:
    settings = get_settings()
    assert settings.chunk_strategy == "sentences"  # the week 14 experiment's winner
    assert split_page(TEXT, settings) == split_sentences(TEXT, 1000)


def test_split_page_uses_characters_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHUNK_STRATEGY", "characters")
    monkeypatch.setenv("CHUNK_SIZE", "120")
    monkeypatch.setenv("CHUNK_OVERLAP", "20")  # validated for both strategies: < size
    get_settings.cache_clear()
    assert split_page(TEXT, get_settings()) == split_text(TEXT, 120, 20)


def test_unknown_strategy_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHUNK_STRATEGY", "frases")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="chunk_strategy"):
        get_settings()

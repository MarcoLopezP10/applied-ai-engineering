"""split_text: the 5 tests from the week 10 guide, plus the edge cases."""

import pytest

from app.ingest import split_text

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

"""extract_pages with real PDFs built by fpdf2."""

import pytest
from conftest import make_pdf

from app.ingest import InvalidPDFError, Page, extract_pages


def test_pages_are_numbered_from_one() -> None:
    pages = extract_pages(make_pdf(["Primera página.", "Segunda página."]))
    assert pages == [Page(1, "Primera página."), Page(2, "Segunda página.")]


def test_blank_pages_are_skipped_but_numbers_stay_real() -> None:
    pages = extract_pages(make_pdf(["Uno.", "", "Tres."]))
    assert [page.number for page in pages] == [1, 3]


def test_whitespace_is_collapsed() -> None:
    [page] = extract_pages(make_pdf(["Hola\n\n   mundo,\tqué tal"]))
    assert page.text == "Hola mundo, qué tal"


def test_pdf_with_no_text_gives_no_pages() -> None:
    assert extract_pages(make_pdf(["", ""])) == []


def test_bytes_that_are_not_a_pdf_are_rejected() -> None:
    with pytest.raises(InvalidPDFError, match="not a PDF"):
        extract_pages(b"hello, I am a text file")


def test_truncated_pdf_is_rejected() -> None:
    pdf = make_pdf(["Texto."])
    with pytest.raises(InvalidPDFError):
        extract_pages(pdf[:40])

"""Ingestion: PDF -> pages -> chunks -> embeddings -> database."""

import io
import re
from typing import NamedTuple

from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import Chunk, Document
from app.llm import Embedder

PDF_MAGIC = b"%PDF-"


class InvalidPDFError(ValueError):
    """The bytes are not a PDF we can read."""


class NoTextError(ValueError):
    """The PDF has no extractable text (for example, a scanned image)."""


class Page(NamedTuple):
    number: int  # 1-based
    text: str


def extract_pages(pdf_bytes: bytes) -> list[Page]:
    """Text of every page that has some, with whitespace collapsed. Pages start at 1."""
    if not pdf_bytes.startswith(PDF_MAGIC):
        raise InvalidPDFError("The file is not a PDF")
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        if reader.is_encrypted:
            raise InvalidPDFError("The PDF is encrypted")
        pages = []
        for number, page in enumerate(reader.pages, start=1):
            text = re.sub(r"\s+", " ", page.extract_text() or "").strip()
            if text:
                pages.append(Page(number, text))
    except PdfReadError as exc:
        raise InvalidPDFError(f"The PDF cannot be read: {exc}") from exc
    return pages


def split_text(text: str, size: int, overlap: int) -> list[str]:
    """Split `text` into chunks of at most `size` characters.

    Each chunk starts about `size - overlap` characters after the previous one, so the
    last words of a chunk are repeated at the start of the next. Cuts fall on spaces
    when possible, so words are not split; a single word longer than `size` is.
    """
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Need size > 0 and 0 <= overlap < size")
    text = text.strip()
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            space = text.rfind(" ", start, end + 1)  # a space right at the limit is fine
            if space > start:
                end = space
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        # Step back `overlap` characters, then forward to the start of a word.
        next_start = max(end - overlap, start + 1)
        while next_start < end and text[next_start - 1] != " ":
            next_start += 1
        # Never start on a space: it would make a chunk shorter for nothing.
        while next_start < len(text) and text[next_start] == " ":
            next_start += 1
        start = next_start
    return [chunk for chunk in chunks if chunk]


def ingest_pdf(session: Session, filename: str, pdf_bytes: bytes, embedder: Embedder) -> Document:
    """Store a PDF as a document with one embedded chunk per piece of each page.

    Chunks are made page by page, so each one knows its page: that is what makes
    citations possible. Embeddings are computed before touching the database, so
    if the API fails nothing is saved.
    """
    settings = get_settings()
    pages = extract_pages(pdf_bytes)
    pieces = [
        (page.number, chunk)
        for page in pages
        for chunk in split_text(page.text, settings.chunk_size, settings.chunk_overlap)
    ]
    if not pieces:
        raise NoTextError("The PDF has no extractable text (is it a scanned image?)")

    vectors = embedder([chunk for _, chunk in pieces])
    document = Document(filename=filename, pages=len(pages))
    document.chunks = [
        Chunk(page=page, text=chunk, embedding=vector)
        for (page, chunk), vector in zip(pieces, vectors, strict=True)
    ]
    session.add(document)
    session.commit()
    return document

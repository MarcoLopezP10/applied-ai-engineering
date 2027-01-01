"""Ingestion: PDF -> pages -> chunks -> embeddings -> database."""

import io
import re
from typing import NamedTuple

from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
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


# A sentence ends at ".", "!" or "?" followed by whitespace. Simple on purpose: it
# also cuts after "et al." or "Fig.", which only makes some "sentences" shorter.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def split_sentences(text: str, size: int, overlap_sentences: int = 1) -> list[str]:
    """Split `text` into chunks of whole sentences, each at most `size` characters.

    Sentences are joined while they fit. Each new chunk starts with the last
    `overlap_sentences` sentences of the previous one, unless that would not leave room
    for the next sentence. A sentence longer than `size` on its own is cut with
    split_text (no overlap), so no chunk is ever longer than `size`.
    """
    if size <= 0 or overlap_sentences < 0:
        raise ValueError("Need size > 0 and overlap_sentences >= 0")
    sentences = [s for s in SENTENCE_END.split(text.strip()) if s]
    chunks: list[str] = []
    current: list[str] = []
    for sentence in sentences:
        if len(sentence) > size:  # too long for any chunk: cut it by characters
            if current:
                chunks.append(" ".join(current))
                current = []
            chunks.extend(split_text(sentence, size, 0))
            continue
        if current and len(" ".join([*current, sentence])) > size:
            chunks.append(" ".join(current))
            current = current[-overlap_sentences:] if overlap_sentences else []
            if len(" ".join([*current, sentence])) > size:
                current = []  # the overlap leaves no room: start clean
        current.append(sentence)
    if current:
        chunks.append(" ".join(current))
    return chunks


def split_page(text: str, settings: Settings) -> list[str]:
    """Chunks of one page with the configured strategy (CHUNK_STRATEGY)."""
    if settings.chunk_strategy == "sentences":
        return split_sentences(text, settings.chunk_size)
    return split_text(text, settings.chunk_size, settings.chunk_overlap)


def ingest_pdf(session: Session, filename: str, pdf_bytes: bytes, embedder: Embedder) -> Document:
    """Store a PDF as a document with one embedded chunk per piece of each page.

    Chunks are made page by page, so each one knows its page: that is what makes
    citations possible. Embeddings are computed before touching the database, so
    if the API fails nothing is saved.
    """
    settings = get_settings()
    pages = extract_pages(pdf_bytes)
    pieces = [(page.number, chunk) for page in pages for chunk in split_page(page.text, settings)]
    if not pieces:
        raise NoTextError("The PDF has no extractable text (is it a scanned image?)")

    vectors = embedder([chunk for _, chunk in pieces])
    document = Document(filename=filename, pages=len(pages), chunking=settings.chunking)
    document.chunks = [
        Chunk(page=page, text=chunk, embedding=vector)
        for (page, chunk), vector in zip(pieces, vectors, strict=True)
    ]
    session.add(document)
    session.commit()
    return document

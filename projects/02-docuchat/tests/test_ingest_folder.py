"""scripts/ingest_folder.py on a real database, with a fake embedder."""

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import Chunk, Document
from scripts.ingest_folder import ingest_folder
from tests.conftest import FakeEmbedder, make_pdf

SENTENCES = " ".join(f"Sentence number {i} is here." for i in range(80))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "b.pdf").write_bytes(make_pdf([SENTENCES]))
    (tmp_path / "a.pdf").write_bytes(make_pdf(["Short page."]))
    (tmp_path / "notes.txt").write_text("not a pdf")
    return tmp_path


def test_ingests_every_pdf_in_name_order(session: Session, folder: Path) -> None:
    done = ingest_folder(session, folder, FakeEmbedder())
    assert [(d.filename, d.chunks) for d in done][0] == ("a.pdf", 1)
    assert [d.filename for d in done] == ["a.pdf", "b.pdf"]
    assert done[1].chunks and done[1].chunks > 1


def test_running_twice_skips_what_is_stored(session: Session, folder: Path) -> None:
    ingest_folder(session, folder, FakeEmbedder())
    embedder = FakeEmbedder()
    again = ingest_folder(session, folder, embedder)
    assert [d.chunks for d in again] == [None, None]
    assert [d.stored_as for d in again] == ["sentences/1000", "sentences/1000"]
    assert embedder.calls == []


def test_uses_the_configured_strategy(
    session: Session, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CHUNK_STRATEGY", "sentences")
    monkeypatch.setenv("CHUNK_SIZE", "200")
    monkeypatch.setenv("CHUNK_OVERLAP", "20")
    get_settings.cache_clear()
    ingest_folder(session, folder, FakeEmbedder())
    chunks = session.scalars(
        select(Chunk.text).join(Document).where(Document.filename == "b.pdf")
    ).all()
    assert len(chunks) > 1
    assert all(len(text) <= 200 and text.endswith(".") for text in chunks)


def test_unreadable_pdfs_are_reported_and_the_rest_ingested(session: Session, folder: Path) -> None:
    (folder / "0-scanned.pdf").write_bytes(make_pdf([""]))  # a page with no text
    (folder / "0-broken.pdf").write_bytes(b"not a pdf at all")
    done = {d.filename: d for d in ingest_folder(session, folder, FakeEmbedder())}
    assert done["0-broken.pdf"].error == "The file is not a PDF"
    assert done["0-scanned.pdf"].error and "no extractable text" in done["0-scanned.pdf"].error
    assert done["a.pdf"].chunks == 1 and done["b.pdf"].chunks  # the good ones still go in

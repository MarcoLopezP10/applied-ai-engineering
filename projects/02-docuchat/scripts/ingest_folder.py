"""Ingest every PDF of a folder (default docs/pdfs/) into the configured database, with
the configured chunking, and say how many chunks each one got.

    uv run python -m scripts.ingest_folder
    CHUNK_STRATEGY=sentences uv run python -m scripts.ingest_folder   # with DATABASE_URL set

A PDF already stored under the same name is skipped, so running it twice adds nothing.
Its chunks stay as they were made: to re-chunk a document, delete it first (DELETE
/documents/{id}) or use another database, as the week 14 experiment does.
"""

import argparse
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import Document, init_db, make_engine, make_session_factory
from app.ingest import InvalidPDFError, NoTextError, ingest_pdf
from app.llm import Embedder, embed
from app.tracing import configure_tracing, flush_traces

PDFS = Path(__file__).resolve().parent.parent / "docs" / "pdfs"


class Ingested(BaseModel):
    filename: str
    chunks: int | None  # None: skipped, because it was already stored or unreadable
    mean_chars: float | None = None
    error: str | None = None  # why an unreadable PDF was skipped
    stored_as: str | None = None  # the chunking of the copy already stored


def ingest_folder(session: Session, folder: Path, embedder: Embedder) -> list[Ingested]:
    """Ingest the folder's PDFs, in name order, that the database does not have yet.

    A PDF that cannot be read or has no text (a scanned image) is reported and skipped,
    so one bad file does not stop the rest. API errors still stop the run: the PDFs
    done so far are stored, and running it again carries on from there."""
    rows = session.execute(select(Document.filename, Document.chunking)).all()
    stored = {filename: chunking for filename, chunking in rows}
    done: list[Ingested] = []
    for pdf in sorted(folder.glob("*.pdf")):
        if pdf.name in stored:
            chunking = stored[pdf.name] or "unknown chunking"
            done.append(Ingested(filename=pdf.name, chunks=None, stored_as=chunking))
            continue
        try:
            document = ingest_pdf(session, pdf.name, pdf.read_bytes(), embedder)
        except (InvalidPDFError, NoTextError) as exc:
            done.append(Ingested(filename=pdf.name, chunks=None, error=str(exc)))
            continue
        sizes = [len(chunk.text) for chunk in document.chunks]
        done.append(
            Ingested(
                filename=pdf.name,
                chunks=len(sizes),
                mean_chars=round(sum(sizes) / len(sizes), 1),
            )
        )
    return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", nargs="?", type=Path, default=PDFS)
    args = parser.parse_args()
    settings = get_settings()
    # Traced like POST /documents when there are Langfuse keys; without them, tracing
    # is switched off properly instead of warning "no active span" on every batch.
    configure_tracing(settings)
    engine = make_engine(settings.database_url)
    init_db(engine)
    with make_session_factory(engine)() as session:
        results = ingest_folder(session, args.folder, embed)
    engine.dispose()
    flush_traces()
    if not results:
        print(f"No PDFs in {args.folder}")
    for result in results:
        if result.error is not None:
            print(f"{result.filename}: skipped, {result.error}")
        elif result.chunks is None:
            print(f"{result.filename}: already stored ({result.stored_as}), skipped")
        else:
            print(
                f"{result.filename}: {result.chunks} chunks of {result.mean_chars} characters "
                f"on average ({settings.chunk_strategy})"
            )


if __name__ == "__main__":
    main()

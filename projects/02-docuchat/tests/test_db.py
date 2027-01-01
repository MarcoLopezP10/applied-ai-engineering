"""Schema and index checks against a real pgvector database."""

import numpy as np
from conftest import FakeEmbedder, make_pdf
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import EMBEDDING_DIM
from app.db import Chunk
from app.ingest import ingest_pdf
from app.retrieval import nearest_chunks


def test_embedding_column_is_vector_768(session: Session) -> None:
    column_type = session.execute(
        text(
            "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
        )
    ).scalar()
    assert column_type == f"vector({EMBEDDING_DIM})"


def test_hnsw_index_uses_cosine_ops(session: Session) -> None:
    definition = session.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'chunks_embedding_hnsw'")
    ).scalar()
    assert "USING hnsw (embedding vector_cosine_ops)" in definition
    assert "m='16'" in definition and "ef_construction='64'" in definition


def test_search_query_can_use_the_hnsw_index(session: Session) -> None:
    ingest_pdf(session, "doc.pdf", make_pdf(["Uno.", "Dos.", "Tres."]), FakeEmbedder())
    # With a handful of rows Postgres prefers a sequential scan; forbid it to see the plan.
    session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = "\n".join(
        row[0]
        for row in session.execute(
            text(
                "EXPLAIN SELECT id FROM chunks ORDER BY embedding <=> "
                "(SELECT embedding FROM chunks LIMIT 1) LIMIT 5"
            )
        )
    )
    assert "Index Scan using chunks_embedding_hnsw" in plan


def test_ingest_keeps_page_numbers_and_unit_vectors(session: Session) -> None:
    document = ingest_pdf(
        session, "doc.pdf", make_pdf(["Página uno.", "", "Página tres."]), FakeEmbedder()
    )
    assert document.pages == 2
    assert [chunk.page for chunk in document.chunks] == [1, 3]
    stored = session.scalars(select(Chunk.embedding).order_by(Chunk.id)).all()
    for vector in stored:
        assert abs(np.linalg.norm(np.array(vector)) - 1) < 1e-5


def test_long_page_becomes_several_chunks_on_the_same_page(session: Session) -> None:
    long_page = "La atención permite al modelo mirar otras palabras de la frase. " * 60
    document = ingest_pdf(session, "long.pdf", make_pdf(["Corta.", long_page]), FakeEmbedder())
    pages = [chunk.page for chunk in document.chunks]
    assert pages[0] == 1
    assert set(pages[1:]) == {2}
    assert len(pages) >= 4


def test_the_app_search_query_uses_the_hnsw_index(session: Session) -> None:
    """EXPLAIN of the exact statement search() runs, join included.

    The guide's query (chunks only) is not enough: a flat join with documents was
    planned as a join plus a sort of every row on a small table. See nearest_chunks.
    """
    ingest_pdf(session, "doc.pdf", make_pdf(["Uno.", "Dos.", "Tres."]), FakeEmbedder())
    session.execute(text("SET LOCAL enable_seqscan = off"))
    statement = nearest_chunks(np.full(EMBEDDING_DIM, 0.1), k=2)
    compiled = statement.compile(session.bind, compile_kwargs={"literal_binds": True})
    plan = "\n".join(row[0] for row in session.execute(text(f"EXPLAIN {compiled}")))
    assert "Index Scan using chunks_embedding_hnsw" in plan


def test_ingest_records_the_chunking(session: Session) -> None:
    document = ingest_pdf(session, "a.pdf", make_pdf(["One. Two."]), FakeEmbedder())
    assert document.chunking == "sentences/1000"


def test_init_db_adds_the_chunking_column_to_an_older_database(database_url: str) -> None:
    from app.db import init_db, make_engine

    engine = make_engine(database_url)
    with engine.begin() as conn:  # the schema before week 14
        conn.execute(text("ALTER TABLE documents DROP COLUMN chunking"))
        conn.execute(text("INSERT INTO documents (filename, pages) VALUES ('old.pdf', 1)"))
    init_db(engine)
    init_db(engine)  # idempotent
    with engine.connect() as conn:
        assert conn.execute(text("SELECT filename, chunking FROM documents")).all() == [
            ("old.pdf", None)
        ]
    engine.dispose()

"""Database: documents and their chunks, each chunk with its page and embedding."""

from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    DateTime,
    Engine,
    ForeignKey,
    Index,
    String,
    Text,
    create_engine,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from app.config import EMBEDDING_DIM


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    pages: Mapped[int]  # pages with extractable text
    # How its chunks were made (Settings.chunking). None: ingested before week 14, when
    # it was not recorded (they were "characters/1000/150" unless the settings changed).
    chunking: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Deleting a document deletes its chunks: in Python ("all, delete-orphan") and in
    # the database (ON DELETE CASCADE), which passive_deletes lets do the work.
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", passive_deletes=True
    )


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    page: Mapped[int]  # 1-based, as a reader counts pages: the base of every citation
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    document: Mapped[Document] = relationship(back_populates="chunks")


# Approximate nearest-neighbour index. vector_cosine_ops must match the operator we
# search with (cosine distance, <=>), or Postgres cannot use it.
Index(
    "chunks_embedding_hnsw",
    Chunk.embedding,
    postgresql_using="hnsw",
    postgresql_with={"m": 16, "ef_construction": 64},
    postgresql_ops={"embedding": "vector_cosine_ops"},
)


def make_engine(database_url: str) -> Engine:
    # pool_pre_ping: a connection dropped by a database restart is replaced, not reused.
    return create_engine(database_url, pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker:
    # expire_on_commit=False: objects stay readable after commit (we return them).
    return sessionmaker(bind=engine, expire_on_commit=False)


# Columns added after the first schema. create_all makes missing tables, never missing
# columns, so each one is added here too. Idempotent, and enough while the schema only
# grows by a column now and then; a real change (a rename, a type) calls for Alembic.
ADDED_COLUMNS = ("ALTER TABLE documents ADD COLUMN IF NOT EXISTS chunking VARCHAR(40)",)


def init_db(engine: Engine) -> None:
    """Create the vector extension, the tables and the HNSW index if they do not exist,
    and add the columns that older databases lack."""
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for statement in ADDED_COLUMNS:
            conn.execute(text(statement))

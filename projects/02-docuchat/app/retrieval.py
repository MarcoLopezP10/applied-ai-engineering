"""Semantic search over the stored chunks."""

from pydantic import BaseModel
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.db import Chunk, Document
from app.llm import Embedder


class SearchHit(BaseModel):
    document_id: int
    document: str  # file name
    page: int
    text: str
    score: float  # 1 - cosine distance: 1 means same direction (same meaning)


def search(session: Session, query: str, k: int, embedder: Embedder) -> list[SearchHit]:
    """The k chunks closest in meaning to `query`, best first.

    With no chunks stored, returns [] without calling the embeddings API.
    """
    if k < 1:
        raise ValueError("k must be at least 1")
    if not session.scalar(select(exists().where(Chunk.id.is_not(None)))):
        return []
    [vector] = embedder([query])
    distance = Chunk.embedding.cosine_distance(vector).label("distance")
    rows = session.execute(
        select(Chunk, Document.filename, distance)
        .join(Document)
        .order_by(distance)  # ORDER BY embedding <=> query LIMIT k: what HNSW speeds up
        .limit(k)
    ).all()
    return [
        SearchHit(
            document_id=chunk.document_id,
            document=filename,
            page=chunk.page,
            text=chunk.text,
            score=round(1 - float(dist), 3),
        )
        for chunk, filename, dist in rows
    ]

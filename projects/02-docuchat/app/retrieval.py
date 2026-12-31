"""Semantic search over the stored chunks."""

import numpy as np
from langfuse import get_client, observe
from pydantic import BaseModel
from sqlalchemy import Select, exists, select
from sqlalchemy.orm import Session

from app.db import Chunk, Document
from app.llm import Embedder


class SearchHit(BaseModel):
    document_id: int
    document: str  # file name
    page: int
    text: str
    score: float  # 1 - cosine distance: 1 means same direction (same meaning)


def nearest_chunks(vector: np.ndarray | list[float], k: int) -> Select:
    """SELECT the k chunks closest to `vector`, with their file name and distance.

    The nearest-neighbour step runs on `chunks` alone, in a subquery, and the join
    comes after. With one flat `chunks JOIN documents ... ORDER BY distance`, using
    the HNSW index is left to the planner's join costs: on a 223-chunk database it
    joined and sorted every row even with enable_seqscan off (on 20,000 chunks it
    did pick the index). The subquery keeps the plan the same at any size, and
    tests/test_db.py checks the plan of this exact statement.
    """
    distance = Chunk.embedding.cosine_distance(vector).label("distance")
    top = (
        select(Chunk.id, distance)
        .order_by(distance)  # ORDER BY embedding <=> query LIMIT k: what HNSW speeds up
        .limit(k)
        .subquery()
    )
    return (
        select(Chunk, Document.filename, top.c.distance)
        .join(top, Chunk.id == top.c.id)
        .join(Document, Document.id == Chunk.document_id)
        .order_by(top.c.distance, Chunk.id)
    )


@observe(name="search", capture_input=False)  # the session and embedder are not data
def search(session: Session, query: str, k: int, embedder: Embedder) -> list[SearchHit]:
    """The k chunks closest in meaning to `query`, best first.

    With no chunks stored, returns [] without calling the embeddings API.
    """
    get_client().update_current_span(input={"query": query, "k": k})
    if k < 1:
        raise ValueError("k must be at least 1")
    if not session.scalar(select(exists().where(Chunk.id.is_not(None)))):
        return []
    [vector] = embedder([query])
    rows = session.execute(nearest_chunks(vector, k)).all()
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

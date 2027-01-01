"""DocuChat API: upload PDFs, search them by meaning and ask questions with cited answers."""

import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from openai import APIConnectionError, APIStatusError
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import Chunk, Document, init_db, make_engine, make_session_factory
from app.generate import AskResponse, answer
from app.ingest import InvalidPDFError, NoTextError, ingest_pdf
from app.llm import ChatError, ChatModel, Embedder, EmbeddingError, chat, embed, is_daily_quota
from app.retrieval import SearchHit, search
from app.tracing import configure_tracing, flush_traces

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Fail at startup, not on the first request: missing key, wrong URL, no database.
    settings = get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    app.state.session_factory = make_session_factory(engine)
    app.state.tracing = configure_tracing(settings)
    yield
    flush_traces()  # send the traces still queued before the process ends
    engine.dispose()


app = FastAPI(
    title="DocuChat",
    description=(
        "Upload PDFs, search them by meaning and ask questions. "
        "Every result and every answer says its page."
    ),
    version="0.2.0",
    lifespan=lifespan,
)


class DocumentOut(BaseModel):
    id: int
    filename: str
    pages: int
    chunks: int
    chunking: str | None  # e.g. "sentences/1000"; None if ingested before it was recorded
    created_at: datetime


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


class AskRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    k: int = Field(default=5, ge=1, le=10, description="How many chunks the model sees")


def get_embedder() -> Embedder:
    return embed


def get_chat_model() -> ChatModel:
    return chat


SessionDep = Annotated[Session, Depends(get_session)]
EmbedderDep = Annotated[Embedder, Depends(get_embedder)]
ChatDep = Annotated[ChatModel, Depends(get_chat_model)]


@app.exception_handler(EmbeddingError)
def embedding_error(request: Request, exc: EmbeddingError) -> JSONResponse:
    logger.error("Invalid embeddings response: %s", exc)
    return JSONResponse(
        status_code=502, content={"detail": "The embeddings service sent an invalid response"}
    )


@app.exception_handler(ChatError)
def chat_error(request: Request, exc: ChatError) -> JSONResponse:
    logger.error("Invalid chat response: %s", exc)
    return JSONResponse(
        status_code=502, content={"detail": "The language model sent an invalid answer"}
    )


# The same SDK errors come from the embeddings and the chat API: one message for both.
@app.exception_handler(APIStatusError)
def gemini_api_error(request: Request, exc: APIStatusError) -> JSONResponse:
    logger.error("Gemini API error %s: %s", exc.status_code, exc)
    if is_daily_quota(exc):
        return JSONResponse(
            status_code=503,
            content={"detail": "The AI service (Gemini) daily quota is used up. Try tomorrow."},
        )
    if exc.status_code in (429, 503):
        return JSONResponse(
            status_code=503,
            content={"detail": "The AI service (Gemini) is busy. Try again in a minute."},
        )
    return JSONResponse(status_code=502, content={"detail": "The AI service (Gemini) failed"})


@app.exception_handler(APIConnectionError)
def gemini_unreachable(request: Request, exc: APIConnectionError) -> JSONResponse:
    logger.error("Gemini API unreachable: %s", exc)
    return JSONResponse(
        status_code=503, content={"detail": "The AI service (Gemini) cannot be reached"}
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/documents", status_code=201)
def upload_document(
    file: Annotated[UploadFile, File(description="A PDF with text (not a scanned image)")],
    session: SessionDep,
    embedder: EmbedderDep,
) -> DocumentOut:
    filename = file.filename or ""
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    content = file.file.read(max_bytes + 1)  # never read more than the limit
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413, detail=f"The PDF is larger than {get_settings().max_upload_mb} MB"
        )
    try:
        document = ingest_pdf(session, filename, content, embedder)
    except InvalidPDFError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NoTextError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return DocumentOut(
        id=document.id,
        filename=document.filename,
        pages=document.pages,
        chunks=len(document.chunks),
        chunking=document.chunking,
        created_at=document.created_at,
    )


@app.get("/documents")
def list_documents(session: SessionDep) -> list[DocumentOut]:
    rows = session.execute(
        select(Document, func.count(Chunk.id))
        .join(Chunk, isouter=True)
        .group_by(Document.id)
        .order_by(Document.id)
    ).all()
    return [
        DocumentOut(
            id=document.id,
            filename=document.filename,
            pages=document.pages,
            chunks=count,
            chunking=document.chunking,
            created_at=document.created_at,
        )
        for document, count in rows
    ]


@app.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: int, session: SessionDep) -> None:
    document = session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    session.delete(document)  # its chunks go too (ON DELETE CASCADE)
    session.commit()


@app.get("/search")
def search_chunks(
    q: Annotated[str, Query(min_length=1, max_length=1000, description="Question or topic")],
    session: SessionDep,
    embedder: EmbedderDep,
    k: Annotated[int, Query(ge=1, le=20, description="How many chunks to return")] = 5,
) -> list[SearchHit]:
    if not q.strip():
        raise HTTPException(status_code=422, detail="The query is empty")
    return search(session, q.strip(), k, embedder)


@app.post("/ask")
def ask(
    body: AskRequest, session: SessionDep, embedder: EmbedderDep, chat_model: ChatDep
) -> AskResponse:
    """Answer from the documents only, citing chunks as [n]. found=false if not there."""
    return answer(session, body.question, body.k, embedder, chat_model)

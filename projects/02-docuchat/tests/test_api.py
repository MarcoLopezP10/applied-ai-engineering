"""The API end to end on a throwaway pgvector database, with fake embeddings."""

import openai
import pytest
from conftest import FakeEmbedder, api_error, make_pdf
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.llm import EmbeddingError
from app.main import app, get_embedder

TRANSFORMER_PDF = [
    "The Transformer relies entirely on attention to draw global dependencies.",
    "Multi-head attention lets the model attend to several positions at once.",
    "La paella valenciana lleva arroz, pollo, conejo y judía verde.",
]


def upload(client: TestClient, pages: list[str], name: str = "paper.pdf") -> dict:
    response = client.post("/documents", files={"file": (name, make_pdf(pages), "application/pdf")})
    assert response.status_code == 201, response.text
    return response.json()


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_upload_stores_pages_and_chunks(client: TestClient, fake_embedder: FakeEmbedder) -> None:
    document = upload(client, TRANSFORMER_PDF)
    assert document["filename"] == "paper.pdf"
    assert document["pages"] == 3
    assert document["chunks"] == 3  # short pages: one chunk each
    assert document["chunking"] == "sentences/1000"
    assert len(fake_embedder.calls) == 1  # all chunks in one embedder call


def test_list_documents(client: TestClient) -> None:
    assert client.get("/documents").json() == []
    first = upload(client, TRANSFORMER_PDF, "a.pdf")
    second = upload(client, ["Docker packs an app with its dependencies."], "b.pdf")
    listed = client.get("/documents").json()
    assert [(d["id"], d["filename"], d["chunks"]) for d in listed] == [
        (first["id"], "a.pdf", 3),
        (second["id"], "b.pdf", 1),
    ]


def test_search_returns_the_right_page_first(client: TestClient) -> None:
    upload(client, TRANSFORMER_PDF)
    hits = client.get("/search", params={"q": "¿qué lleva una paella?", "k": 2}).json()
    assert len(hits) == 2
    assert hits[0]["document"] == "paper.pdf"
    assert hits[0]["page"] == 3
    assert "paella" in hits[0]["text"]
    assert hits[0]["score"] > hits[1]["score"]
    assert hits[0]["score"] > 0.9 > hits[1]["score"]


def test_search_finds_across_documents(client: TestClient) -> None:
    upload(client, TRANSFORMER_PDF, "transformer.pdf")
    upload(client, ["Docker packs an app with its dependencies."], "docker.pdf")
    [hit] = client.get("/search", params={"q": "what is docker", "k": 1}).json()
    assert (hit["document"], hit["page"]) == ("docker.pdf", 1)


def test_search_with_no_documents_skips_the_embeddings_api(
    client: TestClient, fake_embedder: FakeEmbedder
) -> None:
    assert client.get("/search", params={"q": "anything"}).json() == []
    assert fake_embedder.calls == []


@pytest.mark.parametrize(
    "params", [{"q": ""}, {"q": "   "}, {"q": "x", "k": 0}, {"q": "x", "k": 21}, {}]
)
def test_search_rejects_bad_parameters(client: TestClient, params: dict) -> None:
    assert client.get("/search", params=params).status_code == 422


def test_delete_removes_the_document_and_its_chunks(client: TestClient, database_url: str) -> None:
    document = upload(client, TRANSFORMER_PDF)
    assert client.delete(f"/documents/{document['id']}").status_code == 204
    assert client.get("/documents").json() == []
    engine = create_engine(database_url)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM chunks")).scalar() == 0
    engine.dispose()
    assert client.delete(f"/documents/{document['id']}").status_code == 404


def test_non_pdf_name_is_400(client: TestClient) -> None:
    response = client.post("/documents", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert response.status_code == 400
    assert response.json() == {"detail": "Only PDF files are accepted"}


def test_pdf_name_with_other_content_is_400(client: TestClient) -> None:
    response = client.post("/documents", files={"file": ("fake.pdf", b"not a pdf", "text/plain")})
    assert response.status_code == 400
    assert response.json() == {"detail": "The file is not a PDF"}


def test_pdf_without_text_is_422(client: TestClient, fake_embedder: FakeEmbedder) -> None:
    response = client.post(
        "/documents", files={"file": ("scan.pdf", make_pdf(["", ""]), "application/pdf")}
    )
    assert response.status_code == 422
    assert "no extractable text" in response.json()["detail"]
    assert fake_embedder.calls == []


def test_too_large_upload_is_413(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    big = b"%PDF-" + b"0" * (1024 * 1024)
    response = client.post("/documents", files={"file": ("big.pdf", big, "application/pdf")})
    assert response.status_code == 413


@pytest.mark.parametrize(
    ("error", "status", "detail"),
    [
        (api_error(429), 503, "The AI service (Gemini) is busy. Try again in a minute."),
        (api_error(503), 503, "The AI service (Gemini) is busy. Try again in a minute."),
        (api_error(400), 502, "The AI service (Gemini) failed"),
        (
            EmbeddingError("Asked for 3 embeddings, got 2"),
            502,
            "The embeddings service sent an invalid response",
        ),
    ],
)
def test_embedding_failures_save_nothing(
    client: TestClient, error: Exception, status: int, detail: str
) -> None:
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder(error=error)
    response = client.post(
        "/documents", files={"file": ("paper.pdf", make_pdf(TRANSFORMER_PDF), "application/pdf")}
    )
    assert response.status_code == status
    assert response.json() == {"detail": detail}
    assert client.get("/documents").json() == []


def test_embeddings_api_unreachable_is_503(client: TestClient) -> None:
    error = openai.APIConnectionError(request=api_error(500).request)
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder(error=error)
    response = client.post(
        "/documents", files={"file": ("paper.pdf", make_pdf(TRANSFORMER_PDF), "application/pdf")}
    )
    assert response.status_code == 503

"""Integration test: preparar_tabla + buscar against a real PostgreSQL with pgvector.

Embeddings come from the fake client, so no Gemini key is needed. Skipped when
the database is not reachable. Start it with:

    cd practice/semana9 && docker compose up -d db

Each test gets its own throwaway database, so the demo's `frases` table is untouched.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import embeddings_demo
import openai
import psycopg
import pytest
from fakes import FakeClient, api_error, topic_vectorizer
from psycopg import sql
from psycopg.conninfo import make_conninfo

TOPICS = {"perro": 0, "gato": 1, "coche": 2, "paella": 3}
FRASES = [
    "Mi perro ladra a los carteros.",
    "El gato duerme en el sofá.",
    "El coche no arranca con el frío.",
    "La paella del domingo.",
]


def connect_or_skip(url: str) -> psycopg.Connection:
    try:
        return psycopg.connect(url, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable at {url}: {exc}")


@contextmanager
def temporary_database(url: str) -> Iterator[psycopg.Connection]:
    """A whole throwaway database with pgvector, dropped afterwards.

    A schema on the search path is not enough: DROP TABLE frases would fall
    through to public.frases and delete the demo's table.
    """
    dbname = f"test_semana9_{uuid.uuid4().hex[:8]}"
    name = sql.Identifier(dbname)
    with connect_or_skip(url) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        try:
            with embeddings_demo.conectar(make_conninfo(url, dbname=dbname)) as conn:
                yield conn
        finally:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name)
            )


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    with temporary_database(embeddings_demo.database_url()) as connection:
        yield connection


@pytest.fixture
def client() -> FakeClient:
    return FakeClient(topic_vectorizer(TOPICS))


def test_buscar_returns_the_closest_sentences_in_order(
    conn: psycopg.Connection, client: FakeClient
) -> None:
    embeddings_demo.preparar_tabla(conn, FRASES, client)

    results = embeddings_demo.buscar(conn, "un perro grande", k=2, client=client)

    assert len(results) == 2
    (best_text, best_distance), (_, second_distance) = results
    assert best_text == "Mi perro ladra a los carteros."
    assert best_distance == pytest.approx(0.0, abs=1e-3)
    assert best_distance < second_distance <= 1.0


def test_buscar_k_larger_than_table_returns_everything(
    conn: psycopg.Connection, client: FakeClient
) -> None:
    embeddings_demo.preparar_tabla(conn, FRASES, client)
    results = embeddings_demo.buscar(conn, "coche", k=10, client=client)
    assert len(results) == len(FRASES)
    distances = [distance for _, distance in results]
    assert distances == sorted(distances)


def test_preparar_tabla_stores_one_768_vector_per_sentence(
    conn: psycopg.Connection, client: FakeClient
) -> None:
    embeddings_demo.preparar_tabla(conn, FRASES, client)
    rows = conn.execute(
        "SELECT texto, vector_dims(embedding) FROM frases ORDER BY id"
    ).fetchall()
    assert rows == [(texto, 768) for texto in FRASES]


def test_preparar_tabla_twice_replaces_the_rows(
    conn: psycopg.Connection, client: FakeClient
) -> None:
    embeddings_demo.preparar_tabla(conn, FRASES, client)
    embeddings_demo.preparar_tabla(conn, FRASES[:2], client)
    assert conn.execute("SELECT count(*) FROM frases").fetchone() == (2,)


def test_api_failure_keeps_the_previous_table(
    conn: psycopg.Connection, client: FakeClient
) -> None:
    embeddings_demo.preparar_tabla(conn, FRASES, client)
    failing = FakeClient(errors=[api_error(400)])
    with pytest.raises(openai.APIStatusError, match="HTTP 400"):
        embeddings_demo.preparar_tabla(conn, ["otra"], failing)
    assert conn.execute("SELECT count(*) FROM frases").fetchone() == (len(FRASES),)


def test_preparar_tabla_accepts_a_generator(
    conn: psycopg.Connection, client: FakeClient
) -> None:
    embeddings_demo.preparar_tabla(conn, (f for f in FRASES), client)
    assert conn.execute("SELECT count(*) FROM frases").fetchone() == (len(FRASES),)


def test_does_not_touch_the_demo_table(client: FakeClient) -> None:
    """Regression: the tests used to drop public.frases in the main database."""
    url = embeddings_demo.database_url()
    with connect_or_skip(url) as main_db:
        main_db.execute("CREATE TABLE IF NOT EXISTS frases (id serial PRIMARY KEY)")
        before = main_db.execute("SELECT to_regclass('frases')::oid").fetchone()

    with temporary_database(url) as test_db:
        embeddings_demo.preparar_tabla(test_db, FRASES, client)

    with connect_or_skip(url) as main_db:
        after = main_db.execute("SELECT to_regclass('frases')::oid").fetchone()
    assert after == before

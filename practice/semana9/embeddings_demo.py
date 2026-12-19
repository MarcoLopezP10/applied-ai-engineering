"""Week 9 · Semantic search with Gemini embeddings and pgvector.

Embeds 20 sentences with gemini-embedding-001 (768 dimensions), stores them in
PostgreSQL with pgvector and returns the 3 closest to a question by cosine
distance (the `<=>` operator).

    cd practice/semana9 && docker compose up -d db
    uv run python practice/semana9/embeddings_demo.py "deporte con pelota"
    uv run python practice/semana9/embeddings_demo.py          # interactive

Names follow the week 9 guide (FRASES, preparar_tabla, buscar), so the code
can be read side by side with it.
"""

import logging
import os
import sys
import time
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import psycopg
from dotenv import load_dotenv
from openai import APIStatusError, OpenAI
from pgvector.psycopg import register_vector
from psycopg import sql

logger = logging.getLogger(__name__)

# Still available as of Dec 2026 (earliest shutdown: May 2028). Do not swap in
# gemini-embedding-2 as is: it returns ONE vector for a list of texts, and its
# vectors live in a different space, so the stored ones would be useless.
EMBEDDING_MODEL = "gemini-embedding-001"
DIMENSIONES = 768  # small enough to index (pgvector indexes up to 2000)
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_DATABASE_URL = "postgresql://marco:marco@localhost:5432/practicas"

RETRYABLE_STATUS = frozenset({429, 503})  # rate limit and overloaded
MAX_ATTEMPTS = 4
BASE_DELAY_SECONDS = 1.0  # 1 s, 2 s, 4 s between attempts
MAX_RETRY_AFTER_SECONDS = 60.0  # never wait longer than this, whatever the API asks

FRASES = [
    "El Real Madrid ganó la final en el último minuto.",
    "El base del equipo anotó 30 puntos en el partido.",
    "Para el gazpacho hace falta tomate, pepino y aceite.",
    "La paella valenciana lleva arroz, pollo y conejo.",
    "Python es un lenguaje muy usado en ciencia de datos.",
    "FastAPI permite crear APIs REST en pocas líneas.",
    "Docker empaqueta una aplicación con sus dependencias.",
    "Un índice HNSW acelera la búsqueda de vecinos cercanos.",
    "Lisboa tiene tranvías amarillos y miradores preciosos.",
    "En Kioto hay templos y jardines de estilo zen.",
    "Los tipos de interés del BCE afectan a las hipotecas.",
    "Diversificar la cartera reduce el riesgo de inversión.",
    "Mi abuela olvida tomarse las pastillas por la mañana.",
    "Una alarma con voz ayuda a recordar la medicación.",
    "El examen de estadística entra hasta el tema cinco.",
    "La regresión lineal predice un valor numérico.",
    "Hoy hace sol y 20 grados en Madrid.",
    "Mañana lloverá en todo el norte de España.",
    "El portátil se calienta cuando entreno modelos.",
    "Necesito más memoria RAM para cargar el dataset.",
]


class EmbeddingError(RuntimeError):
    """The embeddings API answered, but not with what we asked for."""


def get_client() -> OpenAI:
    """Gemini through the OpenAI SDK. Our own retry loop replaces the SDK's."""
    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise EmbeddingError(
            "GOOGLE_API_KEY is missing: add it to the .env file at the repo root"
        )
    return OpenAI(api_key=api_key, base_url=GEMINI_BASE_URL, max_retries=0)


def database_url() -> str:
    return os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)


def _retry_delay(exc: APIStatusError, attempt: int) -> float:
    """Seconds to wait: the API's Retry-After header if it sends one, else backoff."""
    retry_after = exc.response.headers.get("retry-after")
    try:
        if retry_after is not None:
            return min(max(float(retry_after), 0.0), MAX_RETRY_AFTER_SECONDS)
    except ValueError:
        pass  # an HTTP date instead of seconds: fall back to backoff
    return BASE_DELAY_SECONDS * 2 ** (attempt - 1)


def _create_with_retry(
    client: Any, textos: list[str], sleep: Callable[[float], None]
) -> Any:
    """Call the embeddings endpoint, retrying 429 and 503 with exponential backoff."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return client.embeddings.create(
                model=EMBEDDING_MODEL, input=textos, dimensions=DIMENSIONES
            )
        except APIStatusError as exc:
            if exc.status_code not in RETRYABLE_STATUS or attempt == MAX_ATTEMPTS:
                raise
            delay = _retry_delay(exc, attempt)
            logger.warning(
                "Embeddings API returned %s (attempt %s/%s), retrying in %.0f s",
                exc.status_code,
                attempt,
                MAX_ATTEMPTS,
                delay,
            )
            sleep(delay)
    raise AssertionError("unreachable")  # the loop always returns or raises


def embed(
    textos: Sequence[str],
    client: Any = None,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> list[np.ndarray]:
    """Turn each text into a unit-length vector of DIMENSIONES numbers.

    Raises EmbeddingError if the API returns a different number of vectors
    than texts, or a vector of the wrong size.
    """
    textos = list(textos)
    if not textos:
        return []
    respuesta = _create_with_retry(client or get_client(), textos, sleep)

    datos = list(respuesta.data)
    if len(datos) != len(textos):
        raise EmbeddingError(f"Asked for {len(textos)} embeddings, got {len(datos)}")
    # Keep the API's order unless every item says where it belongs.
    if all(isinstance(d.index, int) for d in datos):
        datos.sort(key=lambda d: d.index)

    vectores = []
    for posicion, dato in enumerate(datos):
        vector = np.asarray(dato.embedding, dtype=np.float32)
        if vector.shape != (DIMENSIONES,):
            raise EmbeddingError(
                f"Embedding {posicion} has {vector.size} dimensions, expected {DIMENSIONES}"
            )
        norma = np.linalg.norm(vector)
        if norma == 0:
            raise EmbeddingError(f"Embedding {posicion} is all zeros")
        # gemini-embedding-001 only normalizes the full 3072-d vectors.
        vectores.append(vector / norma)
    return vectores


def conectar(url: str | None = None) -> psycopg.Connection:
    """Open a connection with pgvector ready (extension created and type registered)."""
    conn = psycopg.connect(url or database_url(), autocommit=True)
    try:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        register_vector(conn)  # teaches psycopg to send and read numpy vectors
    except psycopg.Error:
        conn.close()  # do not leak the connection if pgvector is missing
        raise
    return conn


def preparar_tabla(
    conn: psycopg.Connection, frases: Sequence[str] = FRASES, client: Any = None
) -> None:
    """(Re)create the `frases` table with one embedding per sentence.

    Embeddings are computed first, so an API failure leaves the old table intact.
    """
    frases = list(frases)  # a generator would be empty by the time we zip it
    vectores = embed(frases, client)
    with conn.transaction():
        conn.execute("DROP TABLE IF EXISTS frases")
        conn.execute(
            sql.SQL(
                "CREATE TABLE frases (id serial PRIMARY KEY, texto text NOT NULL, embedding vector({}) NOT NULL)"
            ).format(sql.Literal(DIMENSIONES))
        )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO frases (texto, embedding) VALUES (%s, %s)",
                list(zip(frases, vectores, strict=True)),
            )


def buscar(
    conn: psycopg.Connection, pregunta: str, k: int = 3, client: Any = None
) -> list[tuple[str, float]]:
    """The k sentences closest in meaning to `pregunta`, with their cosine distance (0 = same direction)."""
    if k < 1:
        raise ValueError("k must be at least 1")
    [vector] = embed([pregunta], client)
    filas = conn.execute(
        "SELECT texto, embedding <=> %s AS distancia FROM frases ORDER BY distancia LIMIT %s",
        (vector, k),
    ).fetchall()
    return [(texto, float(distancia)) for texto, distancia in filas]


def _imprimir(conn: psycopg.Connection, pregunta: str, client: Any) -> None:
    print(f"\nPregunta: {pregunta}")
    for texto, distancia in buscar(conn, pregunta, client=client):
        print(f"  {distancia:.3f}  {texto}")


def main(preguntas: Sequence[str]) -> None:
    # Third-party libraries stay at WARNING (httpx logs every request at INFO);
    # our own retry messages are shown.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logger.setLevel(logging.INFO)
    client = get_client()
    with conectar() as conn:
        preparar_tabla(conn, FRASES, client)
        print(
            f"{len(FRASES)} frases guardadas con {EMBEDDING_MODEL} ({DIMENSIONES} dimensiones)."
        )
        if preguntas:
            for pregunta in preguntas:
                _imprimir(conn, pregunta, client)
            return
        print("Pregunta lo que quieras (Enter vacío para salir).")
        while True:
            try:
                pregunta = input("\nPregunta: ").strip()
            except EOFError:
                break
            if not pregunta:
                break
            _imprimir(conn, pregunta, client)


if __name__ == "__main__":
    main(sys.argv[1:])

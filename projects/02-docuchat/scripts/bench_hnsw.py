"""Exact search vs HNSW on random 768-d unit vectors: latency, build time, recall@k.

Runs in its own temporary database (created and dropped here), so it never
touches DocuChat's data. Needs the compose database up.

    uv run python scripts/bench_hnsw.py --rows 20000 --queries 50

Random vectors are a hard case for HNSW (no clusters), so recall here is a
lower bound; real embeddings usually do better.
"""

import argparse
import os
import statistics
import time
import uuid

import numpy as np
import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql

DIM = 768
ADMIN_URL = os.getenv(
    "BENCH_DATABASE_URL", "postgresql://docuchat:docuchat@localhost:5433/docuchat"
)


def unit_vectors(rng: np.random.Generator, n: int) -> np.ndarray:
    vectors = rng.standard_normal((n, DIM)).astype(np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def top_k(conn: psycopg.Connection, query: np.ndarray, k: int) -> tuple[list[int], float]:
    start = time.perf_counter()
    rows = conn.execute(
        "SELECT id FROM items ORDER BY embedding <=> %s LIMIT %s", (query, k)
    ).fetchall()
    return [row[0] for row in rows], (time.perf_counter() - start) * 1000


def run(conn: psycopg.Connection, rows: int, queries: int, k: int, ef_search: int) -> None:
    rng = np.random.default_rng(42)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    conn.execute(f"CREATE TABLE items (id int PRIMARY KEY, embedding vector({DIM}))")

    start = time.perf_counter()
    with conn.cursor().copy("COPY items (id, embedding) FROM STDIN WITH (FORMAT BINARY)") as copy:
        copy.set_types(["int4", "vector"])
        for i, vector in enumerate(unit_vectors(rng, rows)):
            copy.write_row((i, vector))
    print(f"Loaded {rows} vectors in {time.perf_counter() - start:.1f} s")

    probes = unit_vectors(rng, queries)

    conn.execute("SET enable_indexscan = off")  # no index yet anyway; make it explicit
    exact = [top_k(conn, q, k) for q in probes]

    start = time.perf_counter()
    conn.execute(
        "CREATE INDEX ON items USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    )
    build_s = time.perf_counter() - start
    conn.execute("ANALYZE items")

    conn.execute("SET enable_indexscan = on")
    conn.execute("SET enable_seqscan = off")
    conn.execute(sql.SQL("SET hnsw.ef_search = {}").format(sql.Literal(ef_search)))
    plan = conn.execute(
        "EXPLAIN SELECT id FROM items ORDER BY embedding <=> %s LIMIT %s", (probes[0], k)
    ).fetchall()
    approx = [top_k(conn, q, k) for q in probes]

    pairs = zip(approx, exact, strict=True)
    recall = statistics.mean(len(set(a_ids) & set(e_ids)) / k for (a_ids, _), (e_ids, _) in pairs)
    exact_ms = statistics.median(ms for _, ms in exact)
    approx_ms = statistics.median(ms for _, ms in approx)
    print(f"Plan with index: {plan[0][0].strip()} / {plan[1][0].strip()}")
    print(f"HNSW build (m=16, ef_construction=64): {build_s:.1f} s")
    print(f"Median query, exact (seq scan): {exact_ms:.1f} ms")
    print(f"Median query, HNSW (ef_search={ef_search}): {approx_ms:.1f} ms")
    print(f"Speed-up: {exact_ms / approx_ms:.1f}x · recall@{k}: {recall:.3f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=20_000)
    parser.add_argument("--queries", type=int, default=50)
    parser.add_argument("-k", type=int, default=5)
    parser.add_argument("--ef-search", type=int, default=40)
    args = parser.parse_args()

    name = f"bench_hnsw_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            url = psycopg.conninfo.make_conninfo(ADMIN_URL, dbname=name)
            with psycopg.connect(url, autocommit=True) as conn:
                run(conn, args.rows, args.queries, args.k, args.ef_search)
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


if __name__ == "__main__":
    main()

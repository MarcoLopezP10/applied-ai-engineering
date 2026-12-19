"""Week 2 Mini CRUD API, containerized in week 9.

Changes from practice/semana2/miniCRUD_API.py:
- PUT and DELETE on an unknown id return 404 (before: PUT created the task,
  DELETE crashed with a 500 KeyError).
- DELETE answers 204 No Content instead of a 200 with a null body.
- New /health endpoint, used by Docker to know the app is alive.
- New /db-check endpoint: 503 with a clear message when PostgreSQL is
  unreachable or DATABASE_URL is missing.
"""

import logging
import os
import uuid

import psycopg
from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel

logger = logging.getLogger("uvicorn.error")

DB_CONNECT_TIMEOUT_SECONDS = 3

app = FastAPI(
    title="Mini CRUD API",
    description="API to manage tasks with CRUD operations",
    version="1.1.0",
)


class Task(BaseModel):
    id: str | None = None
    title: str
    description: str | None = None
    completed: bool = False


# In memory: tasks are lost when the container restarts.
tasks_db: dict[str, Task] = {}


def _get_or_404(task_id: str) -> Task:
    task = tasks_db.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/db-check")
def db_check() -> dict[str, str]:
    """Check that the API can reach PostgreSQL."""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(
            status_code=503, detail="Database not configured: DATABASE_URL is not set"
        )
    try:
        with psycopg.connect(
            database_url, connect_timeout=DB_CONNECT_TIMEOUT_SECONDS
        ) as conn:
            row = conn.execute("SELECT version()").fetchone()
    except (
        psycopg.Error
    ) as exc:  # unreachable server, wrong credentials or a malformed URL
        # The full error (host, port) goes to the logs, not to the client.
        logger.warning("Database check failed: %s", exc)
        raise HTTPException(
            status_code=503, detail="Database unavailable: cannot connect to PostgreSQL"
        ) from exc
    return {"db": "ok", "version": row[0] if row else "unknown"}


@app.post("/tasks", response_model=Task, status_code=201)
def create_task(task: Task) -> Task:
    task.id = str(uuid.uuid4())
    tasks_db[task.id] = task
    return task


@app.get("/tasks", response_model=list[Task])
def get_tasks() -> list[Task]:
    return list(tasks_db.values())


@app.get("/tasks/{task_id}", response_model=Task)
def get_task(task_id: str) -> Task:
    return _get_or_404(task_id)


@app.put("/tasks/{task_id}", response_model=Task)
def update_task(task_id: str, task: Task) -> Task:
    _get_or_404(task_id)
    task.id = task_id  # the id in the URL wins over any id in the body
    tasks_db[task_id] = task
    return task


@app.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: str) -> Response:
    _get_or_404(task_id)
    del tasks_db[task_id]
    return Response(status_code=204)

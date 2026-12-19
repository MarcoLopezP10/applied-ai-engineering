"""Tests for the containerized CRUD API (practice/semana9/api/main.py)."""

from collections.abc import Iterator

import pytest
from api import main
from fastapi.testclient import TestClient

UNKNOWN_ID = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def client() -> Iterator[TestClient]:
    main.tasks_db.clear()  # every test starts with an empty in-memory store
    with TestClient(main.app) as test_client:
        yield test_client
    main.tasks_db.clear()


def create(client: TestClient, **fields: object) -> dict:
    response = client.post("/tasks", json={"title": "Buy milk", **fields})
    assert response.status_code == 201
    return response.json()


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_assigns_id_and_defaults(client: TestClient) -> None:
    task = create(client)
    assert task["id"]
    assert task["title"] == "Buy milk"
    assert task["description"] is None
    assert task["completed"] is False


def test_create_ignores_client_id(client: TestClient) -> None:
    task = create(client, id="chosen-by-client")
    assert task["id"] != "chosen-by-client"


def test_list_returns_all_tasks(client: TestClient) -> None:
    assert client.get("/tasks").json() == []
    first = create(client, title="One")
    second = create(client, title="Two")
    assert client.get("/tasks").json() == [first, second]


def test_get_by_id(client: TestClient) -> None:
    task = create(client)
    response = client.get(f"/tasks/{task['id']}")
    assert response.status_code == 200
    assert response.json() == task


def test_update_replaces_task_and_keeps_url_id(client: TestClient) -> None:
    task = create(client)
    response = client.put(
        f"/tasks/{task['id']}",
        json={"id": "other", "title": "Buy oat milk", "completed": True},
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated == {
        "id": task["id"],
        "title": "Buy oat milk",
        "description": None,
        "completed": True,
    }
    assert client.get(f"/tasks/{task['id']}").json() == updated


def test_delete_removes_task(client: TestClient) -> None:
    task = create(client)
    response = client.delete(f"/tasks/{task['id']}")
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/tasks/{task['id']}").status_code == 404
    assert client.get("/tasks").json() == []


def test_get_unknown_id_is_404(client: TestClient) -> None:
    response = client.get(f"/tasks/{UNKNOWN_ID}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Task not found"}


def test_update_unknown_id_is_404_and_creates_nothing(client: TestClient) -> None:
    # Regression: in week 2, PUT on an unknown id created the task.
    response = client.put(f"/tasks/{UNKNOWN_ID}", json={"title": "Ghost"})
    assert response.status_code == 404
    assert client.get("/tasks").json() == []


def test_delete_unknown_id_is_404(client: TestClient) -> None:
    # Regression: in week 2, DELETE on an unknown id raised KeyError (500).
    response = client.delete(f"/tasks/{UNKNOWN_ID}")
    assert response.status_code == 404


def test_delete_twice_is_404_the_second_time(client: TestClient) -> None:
    task = create(client)
    assert client.delete(f"/tasks/{task['id']}").status_code == 204
    assert client.delete(f"/tasks/{task['id']}").status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},  # title is required
        {"title": None},
        {"title": "Ok", "completed": "not a bool"},
    ],
)
def test_create_invalid_body_is_422(client: TestClient, body: dict) -> None:
    response = client.post("/tasks", json=body)
    assert response.status_code == 422
    assert client.get("/tasks").json() == []


def test_update_invalid_body_is_422(client: TestClient) -> None:
    task = create(client)
    response = client.put(f"/tasks/{task['id']}", json={"completed": True})
    assert response.status_code == 422
    assert client.get(f"/tasks/{task['id']}").json() == task

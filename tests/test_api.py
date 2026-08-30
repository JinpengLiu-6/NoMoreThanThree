from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.database import Database
from app.main import create_app


@pytest.fixture()
def client(tmp_path):
    database = Database(tmp_path / "api.db")
    app = create_app(database)
    with TestClient(app) as test_client:
        yield test_client
    database.close()


def create_task(client: TestClient, mode: str) -> str:
    response = client.post(
        "/tasks",
        json={"name": "api task", "agent_mode": mode},
    )
    assert response.status_code == 201
    return response.json()["task_id"]


def test_api_runs_successful_task(client: TestClient) -> None:
    task_id = create_task(client, "always_success")

    response = client.post(f"/tasks/{task_id}/run")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["attempt_count"] == 1


def test_api_exposes_ordered_events_for_three_failures(client: TestClient) -> None:
    task_id = create_task(client, "always_retryable_failure")

    response = client.post(f"/tasks/{task_id}/run")
    assert response.status_code == 200
    assert response.json()["status"] == "review_required"

    events_response = client.get(f"/tasks/{task_id}/events")
    assert events_response.status_code == 200
    events = events_response.json()
    event_types = [event["event_type"] for event in events]
    attempts = [
        event["payload"]["attempt"]
        for event in events
        if event["event_type"] == "attempt_started"
    ]

    assert "retry_exhausted" in event_types
    assert "circuit_breaker_opened" in event_types
    assert attempts == [1, 2, 3]
    assert 4 not in attempts


def test_api_human_continue_and_stop(client: TestClient) -> None:
    task_id = create_task(client, "always_retryable_failure")
    client.post(f"/tasks/{task_id}/run")

    continue_response = client.post(f"/tasks/{task_id}/continue")
    assert continue_response.status_code == 200
    assert continue_response.json()["status"] == "pending"
    assert continue_response.json()["attempt_count"] == 0

    run_response = client.post(f"/tasks/{task_id}/run")
    assert run_response.status_code == 200
    assert run_response.json()["status"] == "review_required"

    stop_response = client.post(f"/tasks/{task_id}/stop")
    assert stop_response.status_code == 200
    assert stop_response.json()["status"] == "failed"


def test_api_rejects_run_when_circuit_breaker_is_open(client: TestClient) -> None:
    task_id = create_task(client, "always_retryable_failure")
    client.post(f"/tasks/{task_id}/run")

    response = client.post(f"/tasks/{task_id}/run")

    assert response.status_code == 409


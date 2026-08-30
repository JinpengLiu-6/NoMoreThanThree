from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, status
from pydantic import BaseModel, Field

from app.database import Database
from app.errors import CircuitBreakerOpenError, TaskNotFoundError, WorkflowStateError
from app.executor import StepExecutor
from app.models import AgentMode, EventRecord, TaskSnapshot


class TaskCreate(BaseModel):
    name: str = Field(min_length=1)
    agent_mode: AgentMode = AgentMode.ALWAYS_SUCCESS


class TaskResponse(BaseModel):
    task_id: str
    step_id: str
    name: str
    agent_mode: str
    status: str
    step_status: str
    attempt_count: int
    max_attempts: int
    last_error: str | None
    last_error_type: str | None


class EventResponse(BaseModel):
    id: int
    task_id: str
    step_id: str | None
    event_type: str
    payload: dict[str, Any]
    created_at: str


def snapshot_response(snapshot: TaskSnapshot) -> TaskResponse:
    return TaskResponse(
        task_id=snapshot.task_id,
        step_id=snapshot.step_id,
        name=snapshot.name,
        agent_mode=snapshot.agent_mode.value,
        status=snapshot.status.value,
        step_status=snapshot.step_status.value,
        attempt_count=snapshot.attempt_count,
        max_attempts=snapshot.max_attempts,
        last_error=snapshot.last_error,
        last_error_type=snapshot.last_error_type.value if snapshot.last_error_type else None,
    )


def event_response(event: EventRecord) -> EventResponse:
    return EventResponse(
        id=event.id,
        task_id=event.task_id,
        step_id=event.step_id,
        event_type=event.event_type.value,
        payload=event.payload,
        created_at=event.created_at,
    )


def create_app(database: Database | None = None) -> FastAPI:
    app = FastAPI(title="事不过三")
    app.state.database = database or Database(os.getenv("FAILURE_POLICY_DB", "failure_policy.db"))

    def get_database() -> Database:
        return app.state.database

    def get_executor(db: Database = Depends(get_database)) -> StepExecutor:
        return StepExecutor(db)

    @app.post("/tasks", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
    def create_task(payload: TaskCreate, db: Database = Depends(get_database)) -> TaskResponse:
        snapshot = db.create_task(name=payload.name, agent_mode=payload.agent_mode)
        return snapshot_response(snapshot)

    @app.post("/tasks/{task_id}/run", response_model=TaskResponse)
    def run_task(
        task_id: str,
        executor: StepExecutor = Depends(get_executor),
    ) -> TaskResponse:
        try:
            return snapshot_response(executor.run_task(task_id))
        except TaskNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except CircuitBreakerOpenError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except WorkflowStateError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.get("/tasks/{task_id}", response_model=TaskResponse)
    def get_task(task_id: str, db: Database = Depends(get_database)) -> TaskResponse:
        try:
            return snapshot_response(db.get_task(task_id))
        except TaskNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get("/tasks/{task_id}/events", response_model=list[EventResponse])
    def get_events(task_id: str, db: Database = Depends(get_database)) -> list[EventResponse]:
        try:
            db.get_task(task_id)
        except TaskNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return [event_response(event) for event in db.list_events(task_id)]

    @app.post("/tasks/{task_id}/continue", response_model=TaskResponse)
    def human_continue(
        task_id: str,
        executor: StepExecutor = Depends(get_executor),
    ) -> TaskResponse:
        try:
            return snapshot_response(executor.human_continue(task_id))
        except TaskNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except WorkflowStateError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.post("/tasks/{task_id}/stop", response_model=TaskResponse)
    def human_stop(
        task_id: str,
        executor: StepExecutor = Depends(get_executor),
    ) -> TaskResponse:
        try:
            return snapshot_response(executor.human_stop(task_id))
        except TaskNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except WorkflowStateError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    return app


app = create_app()


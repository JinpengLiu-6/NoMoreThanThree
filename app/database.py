from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.errors import TaskNotFoundError
from app.models import AgentMode, ErrorType, EventRecord, EventType, TaskSnapshot, WorkflowStatus
from app.retry_policy import MAX_ATTEMPTS


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: str | Path = "failure_policy.db") -> None:
        self.path = str(path)
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.initialize()

    def close(self) -> None:
        self.connection.close()

    def initialize(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                agent_mode TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS steps (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                name TEXT NOT NULL,
                status TEXT NOT NULL,
                attempt_count INTEGER NOT NULL,
                max_attempts INTEGER NOT NULL,
                last_error TEXT,
                last_error_type TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(id)
            );

            CREATE TABLE IF NOT EXISTS task_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                step_id TEXT,
                event_type TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(id),
                FOREIGN KEY(step_id) REFERENCES steps(id)
            );
            """
        )
        self.connection.commit()

    def create_task(
        self,
        name: str,
        agent_mode: AgentMode,
        max_attempts: int = MAX_ATTEMPTS,
    ) -> TaskSnapshot:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")

        now = utc_now()
        task_id = str(uuid.uuid4())
        step_id = str(uuid.uuid4())
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO tasks (id, name, agent_mode, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (task_id, name, agent_mode.value, WorkflowStatus.PENDING.value, now, now),
            )
            self.connection.execute(
                """
                INSERT INTO steps (
                    id, task_id, name, status, attempt_count, max_attempts,
                    last_error, last_error_type, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    step_id,
                    task_id,
                    "primary_step",
                    WorkflowStatus.PENDING.value,
                    0,
                    max_attempts,
                    None,
                    None,
                    now,
                    now,
                ),
            )
            self._insert_event(
                task_id=task_id,
                step_id=step_id,
                event_type=EventType.TASK_CREATED,
                payload={
                    "name": name,
                    "agent_mode": agent_mode.value,
                    "max_attempts": max_attempts,
                },
            )
        return self.get_task(task_id)

    def get_task(self, task_id: str) -> TaskSnapshot:
        row = self.connection.execute(
            """
            SELECT
                tasks.id AS task_id,
                steps.id AS step_id,
                tasks.name AS name,
                tasks.agent_mode AS agent_mode,
                tasks.status AS task_status,
                steps.status AS step_status,
                steps.attempt_count AS attempt_count,
                steps.max_attempts AS max_attempts,
                steps.last_error AS last_error,
                steps.last_error_type AS last_error_type
            FROM tasks
            JOIN steps ON steps.task_id = tasks.id
            WHERE tasks.id = ?
            ORDER BY steps.created_at
            LIMIT 1
            """,
            (task_id,),
        ).fetchone()
        if row is None:
            raise TaskNotFoundError(f"Task not found: {task_id}")
        return self._snapshot_from_row(row)

    def update_status(
        self,
        task_id: str,
        status: WorkflowStatus,
        step_status: WorkflowStatus | None = None,
    ) -> None:
        now = utc_now()
        with self.connection:
            self.connection.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                (status.value, now, task_id),
            )
            if step_status is not None:
                self.connection.execute(
                    "UPDATE steps SET status = ?, updated_at = ? WHERE task_id = ?",
                    (step_status.value, now, task_id),
                )

    def record_attempt_failure(
        self,
        task_id: str,
        attempt: int,
        error_type: ErrorType,
        message: str,
    ) -> None:
        now = utc_now()
        with self.connection:
            self.connection.execute(
                """
                UPDATE steps
                SET attempt_count = ?, last_error = ?, last_error_type = ?, updated_at = ?
                WHERE task_id = ?
                """,
                (attempt, message, error_type.value, now, task_id),
            )

    def record_attempt_success(self, task_id: str, attempt: int) -> None:
        now = utc_now()
        with self.connection:
            self.connection.execute(
                """
                UPDATE steps
                SET attempt_count = ?, last_error = NULL, last_error_type = NULL, updated_at = ?
                WHERE task_id = ?
                """,
                (attempt, now, task_id),
            )

    def reset_retry_window(self, task_id: str) -> None:
        now = utc_now()
        with self.connection:
            self.connection.execute(
                """
                UPDATE tasks
                SET status = ?, updated_at = ?
                WHERE id = ?
                """,
                (WorkflowStatus.PENDING.value, now, task_id),
            )
            self.connection.execute(
                """
                UPDATE steps
                SET status = ?, attempt_count = 0, last_error = NULL,
                    last_error_type = NULL, updated_at = ?
                WHERE task_id = ?
                """,
                (WorkflowStatus.PENDING.value, now, task_id),
            )

    def log_event(
        self,
        task_id: str,
        step_id: str | None,
        event_type: EventType,
        payload: dict[str, Any] | None = None,
    ) -> None:
        with self.connection:
            self._insert_event(task_id, step_id, event_type, payload or {})

    def list_events(self, task_id: str) -> list[EventRecord]:
        rows = self.connection.execute(
            """
            SELECT id, task_id, step_id, event_type, payload, created_at
            FROM task_events
            WHERE task_id = ?
            ORDER BY id
            """,
            (task_id,),
        ).fetchall()
        return [
            EventRecord(
                id=row["id"],
                task_id=row["task_id"],
                step_id=row["step_id"],
                event_type=EventType(row["event_type"]),
                payload=json.loads(row["payload"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def _insert_event(
        self,
        task_id: str,
        step_id: str | None,
        event_type: EventType,
        payload: dict[str, Any],
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO task_events (task_id, step_id, event_type, payload, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (task_id, step_id, event_type.value, json.dumps(payload), utc_now()),
        )

    def _snapshot_from_row(self, row: sqlite3.Row) -> TaskSnapshot:
        last_error_type = row["last_error_type"]
        return TaskSnapshot(
            task_id=row["task_id"],
            step_id=row["step_id"],
            name=row["name"],
            agent_mode=AgentMode(row["agent_mode"]),
            status=WorkflowStatus(row["task_status"]),
            step_status=WorkflowStatus(row["step_status"]),
            attempt_count=row["attempt_count"],
            max_attempts=row["max_attempts"],
            last_error=row["last_error"],
            last_error_type=ErrorType(last_error_type) if last_error_type else None,
        )

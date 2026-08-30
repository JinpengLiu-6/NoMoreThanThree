from __future__ import annotations

from app.database import Database
from app.models import EventType, FailureClassification, TaskSnapshot, WorkflowStatus


class CircuitBreaker:
    def open(
        self,
        database: Database,
        task: TaskSnapshot,
        classification: FailureClassification,
    ) -> TaskSnapshot:
        payload = {
            "attempt_count": task.attempt_count,
            "max_attempts": task.max_attempts,
            "error_type": classification.error_type.value,
            "message": classification.message,
        }
        database.log_event(task.task_id, task.step_id, EventType.RETRY_EXHAUSTED, payload)
        database.log_event(
            task.task_id,
            task.step_id,
            EventType.CIRCUIT_BREAKER_OPENED,
            payload,
        )
        database.update_status(
            task.task_id,
            WorkflowStatus.REVIEW_REQUIRED,
            WorkflowStatus.REVIEW_REQUIRED,
        )
        database.log_event(
            task.task_id,
            task.step_id,
            EventType.REVIEW_REQUIRED,
            {"reason": "retry_budget_exhausted"},
        )
        return database.get_task(task.task_id)


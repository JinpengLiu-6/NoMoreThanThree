from __future__ import annotations

from app.circuit_breaker import CircuitBreaker
from app.database import Database
from app.errors import AgentExecutionError, CircuitBreakerOpenError, WorkflowStateError
from app.events import event_payload
from app.failure_classifier import FailureClassifier
from app.mock_agent import MockAgent
from app.models import EventType, FailureKind, TaskSnapshot, WorkflowStatus
from app.retry_policy import RetryPolicy


class StepExecutor:
    def __init__(
        self,
        database: Database,
        agent: MockAgent | None = None,
        classifier: FailureClassifier | None = None,
        retry_policy: RetryPolicy | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        self.database = database
        self.agent = agent or MockAgent()
        self.classifier = classifier or FailureClassifier()
        self.retry_policy = retry_policy or RetryPolicy()
        self.circuit_breaker = circuit_breaker or CircuitBreaker()

    def run_task(self, task_id: str) -> TaskSnapshot:
        task = self.database.get_task(task_id)
        self._ensure_runnable(task)

        self.database.update_status(
            task.task_id,
            WorkflowStatus.RUNNING,
            WorkflowStatus.RUNNING,
        )
        self.database.log_event(
            task.task_id,
            task.step_id,
            EventType.STEP_STARTED,
            {"attempt_count": task.attempt_count},
        )

        while True:
            task = self.database.get_task(task_id)
            attempt = task.attempt_count + 1
            self._ensure_attempt_within_budget(task, attempt)
            self.database.update_status(
                task.task_id,
                WorkflowStatus.RUNNING,
                WorkflowStatus.RUNNING,
            )
            self.database.log_event(
                task.task_id,
                task.step_id,
                EventType.ATTEMPT_STARTED,
                {"attempt": attempt},
            )

            try:
                result = self.agent.run(task.agent_mode, attempt)
            except AgentExecutionError as error:
                outcome = self._handle_failure(task, attempt, error)
                if outcome.status in {
                    WorkflowStatus.REVIEW_REQUIRED,
                    WorkflowStatus.FAILED,
                    WorkflowStatus.CANCELLED,
                }:
                    return outcome
                continue

            self.database.record_attempt_success(task.task_id, attempt)
            self.database.log_event(
                task.task_id,
                task.step_id,
                EventType.ATTEMPT_SUCCEEDED,
                {"attempt": attempt, "message": result.message},
            )
            self.database.update_status(
                task.task_id,
                WorkflowStatus.COMPLETED,
                WorkflowStatus.COMPLETED,
            )
            self.database.log_event(
                task.task_id,
                task.step_id,
                EventType.TASK_COMPLETED,
                {"attempt_count": attempt},
            )
            return self.database.get_task(task.task_id)

    def human_continue(self, task_id: str) -> TaskSnapshot:
        task = self.database.get_task(task_id)
        if task.status != WorkflowStatus.REVIEW_REQUIRED:
            raise WorkflowStateError("Human continue is only allowed from review_required")

        self.database.log_event(
            task.task_id,
            task.step_id,
            EventType.HUMAN_CONTINUE,
            {"previous_attempt_count": task.attempt_count},
        )
        self.database.reset_retry_window(task.task_id)
        return self.database.get_task(task.task_id)

    def human_stop(self, task_id: str) -> TaskSnapshot:
        task = self.database.get_task(task_id)
        if task.status != WorkflowStatus.REVIEW_REQUIRED:
            raise WorkflowStateError("Human stop is only allowed from review_required")

        self.database.log_event(
            task.task_id,
            task.step_id,
            EventType.HUMAN_STOP,
            {"attempt_count": task.attempt_count},
        )
        self.database.update_status(
            task.task_id,
            WorkflowStatus.FAILED,
            WorkflowStatus.FAILED,
        )
        self.database.log_event(
            task.task_id,
            task.step_id,
            EventType.TASK_FAILED,
            {"reason": "human_stop"},
        )
        return self.database.get_task(task.task_id)

    def _handle_failure(
        self,
        task: TaskSnapshot,
        attempt: int,
        error: AgentExecutionError,
    ) -> TaskSnapshot:
        classification = self.classifier.classify(error)
        self.database.record_attempt_failure(
            task.task_id,
            attempt,
            classification.error_type,
            classification.message,
        )
        self.database.log_event(
            task.task_id,
            task.step_id,
            EventType.ATTEMPT_FAILED,
            event_payload(
                attempt=attempt,
                error_type=classification.error_type.value,
                failure_kind=classification.kind.value,
                message=classification.message,
            ),
        )

        updated_task = self.database.get_task(task.task_id)
        if classification.kind == FailureKind.NON_RETRYABLE:
            self.database.log_event(
                task.task_id,
                task.step_id,
                EventType.NON_RETRYABLE_ERROR,
                event_payload(
                    attempt=attempt,
                    error_type=classification.error_type.value,
                    message=classification.message,
                ),
            )
            self.database.update_status(
                task.task_id,
                WorkflowStatus.REVIEW_REQUIRED,
                WorkflowStatus.REVIEW_REQUIRED,
            )
            self.database.log_event(
                task.task_id,
                task.step_id,
                EventType.REVIEW_REQUIRED,
                {"reason": "non_retryable_error"},
            )
            return self.database.get_task(task.task_id)

        if self.retry_policy.should_retry(
            classification,
            updated_task.attempt_count,
            updated_task.max_attempts,
        ):
            self.database.update_status(
                task.task_id,
                WorkflowStatus.RETRYING,
                WorkflowStatus.RETRYING,
            )
            self.database.log_event(
                task.task_id,
                task.step_id,
                EventType.RETRY_SCHEDULED,
                event_payload(
                    next_attempt=attempt + 1,
                    attempt_count=updated_task.attempt_count,
                    max_attempts=updated_task.max_attempts,
                ),
            )
            return self.database.get_task(task.task_id)

        return self.circuit_breaker.open(self.database, updated_task, classification)

    def _ensure_runnable(self, task: TaskSnapshot) -> None:
        if task.status == WorkflowStatus.REVIEW_REQUIRED:
            raise CircuitBreakerOpenError(
                "Circuit breaker is open; human continue or stop is required"
            )
        if task.status in {
            WorkflowStatus.COMPLETED,
            WorkflowStatus.FAILED,
            WorkflowStatus.CANCELLED,
        }:
            raise WorkflowStateError(f"Task cannot run from status {task.status.value}")

    def _ensure_attempt_within_budget(self, task: TaskSnapshot, attempt: int) -> None:
        if attempt > task.max_attempts:
            raise CircuitBreakerOpenError(
                "Retry budget is exhausted; refusing to start another attempt"
            )

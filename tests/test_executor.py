from __future__ import annotations

import pytest

from app.database import Database
from app.errors import CircuitBreakerOpenError, WorkflowStateError
from app.executor import StepExecutor
from app.models import AgentMode, WorkflowStatus


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    yield database
    database.close()


@pytest.fixture()
def executor(db):
    return StepExecutor(db)


def event_types(db: Database, task_id: str) -> list[str]:
    return [event.event_type.value for event in db.list_events(task_id)]


def attempt_numbers(db: Database, task_id: str) -> list[int]:
    return [
        event.payload["attempt"]
        for event in db.list_events(task_id)
        if event.event_type.value == "attempt_started"
    ]


def test_first_attempt_success(db: Database, executor: StepExecutor) -> None:
    task = db.create_task("success", AgentMode.ALWAYS_SUCCESS)

    result = executor.run_task(task.task_id)

    assert result.status == WorkflowStatus.COMPLETED
    assert result.attempt_count == 1


def test_fail_once_then_success(db: Database, executor: StepExecutor) -> None:
    task = db.create_task("recover once", AgentMode.FAIL_ONCE_THEN_SUCCESS)

    result = executor.run_task(task.task_id)

    assert result.status == WorkflowStatus.COMPLETED
    assert result.attempt_count == 2


def test_third_attempt_success(db: Database, executor: StepExecutor) -> None:
    task = db.create_task("third attempt", AgentMode.FAIL_TWICE_THEN_SUCCESS)

    result = executor.run_task(task.task_id)

    assert result.status == WorkflowStatus.COMPLETED
    assert result.attempt_count == 3
    assert attempt_numbers(db, task.task_id) == [1, 2, 3]


def test_three_failures_open_circuit_breaker_without_attempt_four(
    db: Database,
    executor: StepExecutor,
) -> None:
    task = db.create_task("three failures", AgentMode.ALWAYS_RETRYABLE_FAILURE)

    result = executor.run_task(task.task_id)
    events = event_types(db, task.task_id)

    assert result.status == WorkflowStatus.REVIEW_REQUIRED
    assert result.attempt_count == 3
    assert "retry_exhausted" in events
    assert "circuit_breaker_opened" in events
    assert attempt_numbers(db, task.task_id) == [1, 2, 3]
    assert 4 not in attempt_numbers(db, task.task_id)


def test_non_retryable_failure_goes_to_review_without_retry(
    db: Database,
    executor: StepExecutor,
) -> None:
    task = db.create_task("workspace violation", AgentMode.NON_RETRYABLE_FAILURE)

    result = executor.run_task(task.task_id)
    events = event_types(db, task.task_id)

    assert result.status == WorkflowStatus.REVIEW_REQUIRED
    assert result.attempt_count == 1
    assert "non_retryable_error" in events
    assert "retry_scheduled" not in events
    assert attempt_numbers(db, task.task_id) == [1]


def test_human_continue_resets_retry_window_and_keeps_three_attempt_limit(
    db: Database,
    executor: StepExecutor,
) -> None:
    task = db.create_task("manual continue", AgentMode.ALWAYS_RETRYABLE_FAILURE)
    first_window = executor.run_task(task.task_id)
    assert first_window.status == WorkflowStatus.REVIEW_REQUIRED
    assert first_window.attempt_count == 3

    reset = executor.human_continue(task.task_id)
    assert reset.status == WorkflowStatus.PENDING
    assert reset.attempt_count == 0
    assert "human_continue" in event_types(db, task.task_id)

    second_window = executor.run_task(task.task_id)
    starts = attempt_numbers(db, task.task_id)

    assert second_window.status == WorkflowStatus.REVIEW_REQUIRED
    assert second_window.attempt_count == 3
    assert starts == [1, 2, 3, 1, 2, 3]
    assert 4 not in starts


def test_human_stop_marks_task_failed_and_blocks_future_run(
    db: Database,
    executor: StepExecutor,
) -> None:
    task = db.create_task("manual stop", AgentMode.ALWAYS_RETRYABLE_FAILURE)
    executor.run_task(task.task_id)

    stopped = executor.human_stop(task.task_id)

    assert stopped.status == WorkflowStatus.FAILED
    assert "human_stop" in event_types(db, task.task_id)
    assert "task_failed" in event_types(db, task.task_id)
    with pytest.raises(WorkflowStateError):
        executor.run_task(task.task_id)


def test_circuit_breaker_blocks_execution_without_attempt_four(
    db: Database,
    executor: StepExecutor,
) -> None:
    task = db.create_task("blocked", AgentMode.ALWAYS_RETRYABLE_FAILURE)
    executor.run_task(task.task_id)

    with pytest.raises(CircuitBreakerOpenError):
        executor.run_task(task.task_id)

    assert attempt_numbers(db, task.task_id) == [1, 2, 3]


def test_max_attempts_one_exhausts_after_first_failure_without_retry(
    db: Database,
    executor: StepExecutor,
) -> None:
    task = db.create_task(
        "single attempt budget",
        AgentMode.ALWAYS_RETRYABLE_FAILURE,
        max_attempts=1,
    )

    result = executor.run_task(task.task_id)
    events = event_types(db, task.task_id)

    assert result.status == WorkflowStatus.REVIEW_REQUIRED
    assert result.attempt_count == 1
    assert result.max_attempts == 1
    assert attempt_numbers(db, task.task_id) == [1]
    assert "retry_exhausted" in events
    assert "circuit_breaker_opened" in events
    assert "retry_scheduled" not in events
    assert 2 not in attempt_numbers(db, task.task_id)


def test_max_attempts_two_exhausts_after_second_failure_without_attempt_three(
    db: Database,
    executor: StepExecutor,
) -> None:
    task = db.create_task(
        "two attempt budget",
        AgentMode.ALWAYS_RETRYABLE_FAILURE,
        max_attempts=2,
    )

    result = executor.run_task(task.task_id)
    events = event_types(db, task.task_id)

    assert result.status == WorkflowStatus.REVIEW_REQUIRED
    assert result.attempt_count == 2
    assert result.max_attempts == 2
    assert attempt_numbers(db, task.task_id) == [1, 2]
    assert "retry_scheduled" in events
    assert "retry_exhausted" in events
    assert "circuit_breaker_opened" in events
    assert 3 not in attempt_numbers(db, task.task_id)


def test_human_continue_preserves_custom_max_attempts(
    db: Database,
    executor: StepExecutor,
) -> None:
    task = db.create_task(
        "manual continue preserves budget",
        AgentMode.ALWAYS_RETRYABLE_FAILURE,
        max_attempts=2,
    )
    first_window = executor.run_task(task.task_id)
    assert first_window.status == WorkflowStatus.REVIEW_REQUIRED
    assert first_window.attempt_count == 2
    assert first_window.max_attempts == 2

    reset = executor.human_continue(task.task_id)
    assert reset.status == WorkflowStatus.PENDING
    assert reset.attempt_count == 0
    assert reset.max_attempts == 2

    second_window = executor.run_task(task.task_id)

    assert second_window.status == WorkflowStatus.REVIEW_REQUIRED
    assert second_window.attempt_count == 2
    assert second_window.max_attempts == 2
    assert attempt_numbers(db, task.task_id) == [1, 2, 1, 2]
    assert 3 not in attempt_numbers(db, task.task_id)

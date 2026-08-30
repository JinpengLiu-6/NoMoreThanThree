from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class WorkflowStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    RETRYING = "retrying"
    REVIEW_REQUIRED = "review_required"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class FailureKind(str, Enum):
    RETRYABLE = "retryable"
    NON_RETRYABLE = "non_retryable"


class ErrorType(str, Enum):
    TIMEOUT = "timeout"
    TEMPORARY_MODEL_UNAVAILABLE = "temporary_model_unavailable"
    NETWORK_ERROR = "network_error"
    RATE_LIMIT = "rate_limit"
    TEMPORARY_CLI_ERROR = "temporary_cli_error"
    TEMPORARY_PROCESS_FAILURE = "temporary_process_failure"
    PERMISSION_VIOLATION = "permission_violation"
    WORKSPACE_VIOLATION = "workspace_violation"
    SECURITY_POLICY_VIOLATION = "security_policy_violation"
    INVALID_CONFIGURATION = "invalid_configuration"
    INVALID_COMMAND = "invalid_command"
    USER_CANCELLATION = "user_cancellation"
    UNKNOWN = "unknown"


class AgentMode(str, Enum):
    ALWAYS_SUCCESS = "always_success"
    FAIL_ONCE_THEN_SUCCESS = "fail_once_then_success"
    FAIL_TWICE_THEN_SUCCESS = "fail_twice_then_success"
    ALWAYS_RETRYABLE_FAILURE = "always_retryable_failure"
    NON_RETRYABLE_FAILURE = "non_retryable_failure"


class EventType(str, Enum):
    TASK_CREATED = "task_created"
    STEP_STARTED = "step_started"
    ATTEMPT_STARTED = "attempt_started"
    ATTEMPT_FAILED = "attempt_failed"
    ATTEMPT_SUCCEEDED = "attempt_succeeded"
    RETRY_SCHEDULED = "retry_scheduled"
    RETRY_EXHAUSTED = "retry_exhausted"
    NON_RETRYABLE_ERROR = "non_retryable_error"
    CIRCUIT_BREAKER_OPENED = "circuit_breaker_opened"
    REVIEW_REQUIRED = "review_required"
    HUMAN_CONTINUE = "human_continue"
    HUMAN_STOP = "human_stop"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"


@dataclass(frozen=True)
class FailureClassification:
    kind: FailureKind
    error_type: ErrorType
    message: str


@dataclass(frozen=True)
class TaskSnapshot:
    task_id: str
    step_id: str
    name: str
    agent_mode: AgentMode
    status: WorkflowStatus
    step_status: WorkflowStatus
    attempt_count: int
    max_attempts: int
    last_error: str | None
    last_error_type: ErrorType | None


@dataclass(frozen=True)
class EventRecord:
    id: int
    task_id: str
    step_id: str | None
    event_type: EventType
    payload: dict[str, Any]
    created_at: str


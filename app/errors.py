from __future__ import annotations

from app.models import ErrorType


class FailurePolicyError(Exception):
    """Base class for expected workflow failures."""


class AgentExecutionError(FailurePolicyError):
    def __init__(self, error_type: ErrorType, message: str) -> None:
        self.error_type = error_type
        super().__init__(message)


class WorkflowStateError(FailurePolicyError):
    """Raised when a task operation is invalid for the current workflow state."""


class TaskNotFoundError(FailurePolicyError):
    """Raised when a task id does not exist."""


class CircuitBreakerOpenError(WorkflowStateError):
    """Raised when automation tries to run while human review is required."""


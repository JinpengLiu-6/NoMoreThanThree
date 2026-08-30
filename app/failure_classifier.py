from __future__ import annotations

from app.errors import AgentExecutionError
from app.models import ErrorType, FailureClassification, FailureKind


class FailureClassifier:
    RETRYABLE_ERRORS = {
        ErrorType.TIMEOUT,
        ErrorType.TEMPORARY_MODEL_UNAVAILABLE,
        ErrorType.NETWORK_ERROR,
        ErrorType.RATE_LIMIT,
        ErrorType.TEMPORARY_CLI_ERROR,
        ErrorType.TEMPORARY_PROCESS_FAILURE,
    }

    NON_RETRYABLE_ERRORS = {
        ErrorType.PERMISSION_VIOLATION,
        ErrorType.WORKSPACE_VIOLATION,
        ErrorType.SECURITY_POLICY_VIOLATION,
        ErrorType.INVALID_CONFIGURATION,
        ErrorType.INVALID_COMMAND,
        ErrorType.USER_CANCELLATION,
    }

    def classify(self, error: AgentExecutionError) -> FailureClassification:
        if error.error_type in self.RETRYABLE_ERRORS:
            kind = FailureKind.RETRYABLE
        elif error.error_type in self.NON_RETRYABLE_ERRORS:
            kind = FailureKind.NON_RETRYABLE
        else:
            kind = FailureKind.NON_RETRYABLE

        return FailureClassification(
            kind=kind,
            error_type=error.error_type,
            message=str(error),
        )


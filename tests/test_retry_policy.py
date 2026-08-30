from app.models import ErrorType, FailureClassification, FailureKind
from app.retry_policy import MAX_ATTEMPTS, RetryPolicy


def test_max_attempts_means_three_total_attempts() -> None:
    policy = RetryPolicy()
    retryable = FailureClassification(
        kind=FailureKind.RETRYABLE,
        error_type=ErrorType.TIMEOUT,
        message="temporary timeout",
    )

    assert MAX_ATTEMPTS == 3
    assert policy.should_retry(retryable, attempt_count=1)
    assert policy.should_retry(retryable, attempt_count=2)
    assert not policy.should_retry(retryable, attempt_count=3)
    assert policy.is_exhausted(3)


def test_non_retryable_failures_are_never_retried() -> None:
    policy = RetryPolicy()
    non_retryable = FailureClassification(
        kind=FailureKind.NON_RETRYABLE,
        error_type=ErrorType.WORKSPACE_VIOLATION,
        message="workspace violation",
    )

    assert not policy.should_retry(non_retryable, attempt_count=1)


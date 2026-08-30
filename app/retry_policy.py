from __future__ import annotations

from app.models import FailureClassification, FailureKind


MAX_ATTEMPTS = 3


class RetryPolicy:
    def should_retry(
        self,
        classification: FailureClassification,
        attempt_count: int,
        max_attempts: int,
    ) -> bool:
        return (
            classification.kind == FailureKind.RETRYABLE
            and not self.is_exhausted(attempt_count, max_attempts)
        )

    def is_exhausted(self, attempt_count: int, max_attempts: int) -> bool:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        return attempt_count >= max_attempts

from __future__ import annotations

from dataclasses import dataclass

from app.models import FailureClassification, FailureKind


MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = MAX_ATTEMPTS

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")

    def should_retry(
        self,
        classification: FailureClassification,
        attempt_count: int,
    ) -> bool:
        return (
            classification.kind == FailureKind.RETRYABLE
            and not self.is_exhausted(attempt_count)
        )

    def is_exhausted(self, attempt_count: int) -> bool:
        return attempt_count >= self.max_attempts


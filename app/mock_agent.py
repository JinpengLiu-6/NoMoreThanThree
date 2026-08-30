from __future__ import annotations

from dataclasses import dataclass

from app.errors import AgentExecutionError
from app.models import AgentMode, ErrorType


@dataclass(frozen=True)
class AgentResult:
    message: str


class MockAgent:
    def run(self, mode: AgentMode, attempt: int) -> AgentResult:
        if mode == AgentMode.ALWAYS_SUCCESS:
            return AgentResult(message="Mock agent completed successfully")

        if mode == AgentMode.FAIL_ONCE_THEN_SUCCESS:
            if attempt == 1:
                raise AgentExecutionError(ErrorType.TIMEOUT, "Mock agent timed out")
            return AgentResult(message="Mock agent recovered after one failure")

        if mode == AgentMode.FAIL_TWICE_THEN_SUCCESS:
            if attempt < 3:
                raise AgentExecutionError(ErrorType.NETWORK_ERROR, "Mock network error")
            return AgentResult(message="Mock agent recovered on the third attempt")

        if mode == AgentMode.ALWAYS_RETRYABLE_FAILURE:
            raise AgentExecutionError(
                ErrorType.TEMPORARY_PROCESS_FAILURE,
                "Mock temporary process failure",
            )

        if mode == AgentMode.NON_RETRYABLE_FAILURE:
            raise AgentExecutionError(
                ErrorType.WORKSPACE_VIOLATION,
                "Mock workspace violation",
            )

        raise AgentExecutionError(ErrorType.UNKNOWN, f"Unsupported mock mode: {mode}")


# 事不过三

Retry Budget & Circuit Breaker for AI Agent Workflows

AI agents are probabilistic components.

A reliable workflow should not allow an agent to retry indefinitely. 事不过三 implements a retry-budget based failure policy: an automated step may execute at most three times. After the third failure, the circuit breaker opens and control returns to a human operator.

## Why

Unbounded agent retries waste API quota, tokens, CPU/GPU resources, and developer attention. Worse, repeated autonomous execution can keep modifying a workspace after the system is already in a bad state.

This project models the failure policy needed by an AI Manager workflow:

```text
Dashboard / Discord
        |
        v
FastAPI Backend
        |
        v
Workflow / Task Manager
        |
        v
Planner / Coder / Reviewer / Designer Agents
        |
        v
Events / Logs / Artifacts
        |
        v
Human Approval
```

The goal is not a large codebase. The goal is to show how an unstable AI agent can be placed inside a controlled engineering process.

## Core Rule

```text
MAX_ATTEMPTS = 3
```

This means:

```text
3 total attempts
```

It does not mean:

```text
1 initial attempt + 3 retries
```

The correct retry window is:

```text
Attempt 1
failure

Attempt 2
failure

Attempt 3
failure

STOP
```

There is never an automatic Attempt 4.

## Architecture

```text
                  ┌─────────────┐
                  │    Task     │
                  └──────┬──────┘
                         │
                         ▼
                  ┌─────────────┐
                  │  Executor   │
                  └──────┬──────┘
                         │
                         ▼
                  ┌─────────────┐
                  │    Agent    │
                  └──────┬──────┘
                         │
              ┌──────────┴──────────┐
              │                     │
           Success                Failure
              │                     │
              ▼                     ▼
         Completed         Failure Classifier
                                    │
                          ┌─────────┴─────────┐
                          │                   │
                    Retryable          Non-retryable
                          │                   │
                          ▼                   ▼
                    Retry Policy        Human Review
                          │
                ┌─────────┴─────────┐
                │                   │
     attempts < max_attempts  attempts == max_attempts
                │                   │
              Retry          Circuit Breaker
                                    │
                                    ▼
                             review_required
                                    │
                         ┌──────────┴──────────┐
                         │                     │
                      Continue                Stop
```

Main modules:

- `app/retry_policy.py` owns retry-budget decisions.
- `app/failure_classifier.py` maps agent errors to retryable or non-retryable failures.
- `app/circuit_breaker.py` opens the breaker when the retry budget is exhausted.
- `app/executor.py` coordinates the agent, classifier, retry policy, circuit breaker, and event log.
- `app/database.py` persists task state, step state, and structured events in SQLite.
- `app/main.py` exposes the FastAPI API.

## State Machine

Supported states:

```text
pending
running
retrying
review_required
completed
failed
cancelled
```

Successful execution:

```text
pending -> running -> completed
```

Retryable failure:

```text
running -> retrying -> running
```

Third consecutive retryable failure:

```text
running
  -> retry_exhausted event
  -> circuit_breaker_opened event
  -> review_required
```

Non-retryable failure:

```text
running
  -> non_retryable_error event
  -> review_required
```

The implementation sends non-retryable failures to human review instead of immediately marking the task `failed`, because the operator may want to fix configuration or workspace state and explicitly continue with a fresh retry window.

## Failure Classification

The `FailureClassifier` is separate from the executor. It classifies failures as facts about the error, not as workflow decisions.

Retryable errors include:

- `timeout`
- `temporary_model_unavailable`
- `network_error`
- `rate_limit`
- `temporary_cli_error`
- `temporary_process_failure`

Non-retryable errors include:

- `permission_violation`
- `workspace_violation`
- `security_policy_violation`
- `invalid_configuration`
- `invalid_command`
- `user_cancellation`

Unknown errors default to non-retryable because autonomous retries should be conservative when the system cannot classify a failure.

## Retry Budget

`RetryPolicy` answers two questions:

- Is this failure retryable?
- Is there budget left in this retry window?

The attempt counter is incremented after each actual agent execution. The retry decision is made after the failure is recorded, so `attempt_count >= max_attempts` is already exhausted.

```text
max_attempts = 3
attempt_count = 1 -> retry allowed
attempt_count = 2 -> retry allowed
attempt_count = 3 -> exhausted
```

## Circuit Breaker

When retryable failures reach the step's persisted `max_attempts`, the circuit breaker opens:

1. Automatic retry stops.
2. A `retry_exhausted` event is recorded.
3. A `circuit_breaker_opened` event is recorded.
4. The task and step move to `review_required`.
5. `attempt_count`, `last_error`, and `last_error_type` remain persisted for inspection.

While the task is `review_required`, `POST /tasks/{task_id}/run` is rejected with HTTP 409. This prevents a hidden Attempt 4.

## Human-in-the-loop

When a task reaches `review_required`, the operator has two choices.

Continue:

```text
POST /tasks/{task_id}/continue
```

This records `human_continue`, resets `attempt_count` to `0`, clears the last error, and opens a new retry window using the step's persisted `max_attempts`.

Stop:

```text
POST /tasks/{task_id}/stop
```

This records `human_stop`, marks the task `failed`, records `task_failed`, and blocks future automatic execution.

## Structured Events

Events are append-only facts stored in SQLite. They are not the current state; they explain how the current state happened.

Example event:

```json
{
  "event_type": "attempt_failed",
  "task_id": "xxx",
  "step_id": "xxx",
  "payload": {
    "attempt": 2,
    "error_type": "timeout",
    "message": "Mock agent timed out"
  },
  "created_at": "2026-08-30T00:00:00+00:00"
}
```

Important event types:

- `task_created`
- `step_started`
- `attempt_started`
- `attempt_failed`
- `attempt_succeeded`
- `retry_scheduled`
- `retry_exhausted`
- `non_retryable_error`
- `circuit_breaker_opened`
- `review_required`
- `human_continue`
- `human_stop`
- `task_completed`
- `task_failed`

## API

Create a task:

```http
POST /tasks
```

```json
{
  "name": "test codex task",
  "agent_mode": "always_retryable_failure"
}
```

Run a task:

```http
POST /tasks/{task_id}/run
```

Get a task:

```http
GET /tasks/{task_id}
```

Get ordered events:

```http
GET /tasks/{task_id}/events
```

Human continue:

```http
POST /tasks/{task_id}/continue
```

Human stop:

```http
POST /tasks/{task_id}/stop
```

## Tests

The test suite covers:

- First attempt success.
- Fail once then success.
- Fail twice then third attempt success.
- Three retryable failures open the circuit breaker.
- No Attempt 4 exists after exhaustion.
- Non-retryable workspace violation does not retry.
- Human Continue records an event and resets the retry window.
- Human Stop marks the task failed and blocks future runs.
- API endpoints expose the same behavior and ordered event log.

Run:

```bash
pytest -v
```

## CI

Every push and pull request runs the full pytest suite through GitHub Actions.

## Running the Project

Install dependencies:

```bash
pip install -r requirements.txt
```

Start the API:

```bash
uvicorn app.main:app --reload
```

Create and run a task:

```bash
curl -X POST http://127.0.0.1:8000/tasks \
  -H "Content-Type: application/json" \
  -d "{\"name\":\"test codex task\",\"agent_mode\":\"always_retryable_failure\"}"
```

Then run:

```bash
curl -X POST http://127.0.0.1:8000/tasks/{task_id}/run
```

Inspect events:

```bash
curl http://127.0.0.1:8000/tasks/{task_id}/events
```

## Design Decisions

- SQLite is used directly through `sqlite3`; no ORM is needed for this scale.
- `max_attempts` stored on the step is the single source of truth for retry budget. `MAX_ATTEMPTS = 3` is only the default used when creating a task.
- The executor coordinates decisions but delegates classification, retry budget, circuit opening, and persistence.
- Non-retryable errors move to `review_required` so a human can decide whether the task should continue after external correction.
- The event log is append-only and structured as JSON payloads for easy future ingestion by AI Manager dashboards.
- The mock agent is deterministic so tests can prove exact attempt counts and event order.

## Future Integration with AI Manager

In AI Manager, this project can become the failure-policy layer between the workflow manager and real agents such as Qwen Planner, Codex Coder, Claude Reviewer, and ComfyUI Designer.

The integration point is the executor boundary:

```text
Workflow Manager -> StepExecutor -> Real Agent Adapter
```

The same retry policy, classifier, circuit breaker, and event store can remain stable while the mock agent is replaced by production adapters.

Future additions could include:

- Agent-specific failure classifiers.
- Dashboard views over `task_events`.
- Human approval metadata.
- Backoff scheduling.
- Multi-step workflows.
- Artifact links for failed attempts.

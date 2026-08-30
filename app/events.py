from __future__ import annotations

from typing import Any

from app.models import EventType


def event_payload(**values: Any) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}


def event_name(event_type: EventType | str) -> str:
    if isinstance(event_type, EventType):
        return event_type.value
    return event_type


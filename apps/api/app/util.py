"""Малки общи помощници."""

from datetime import datetime, timezone

from fastapi import HTTPException


def parse_before(value: str) -> datetime:
    """`?before=` курсор (ISO-8601) -> aware datetime; 422 при невалиден вход."""
    try:
        dt = datetime.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        raise HTTPException(status_code=422, detail="invalid_before")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt

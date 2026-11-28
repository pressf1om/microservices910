from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def now() -> str:
    return datetime.now(UTC).isoformat()


def new_id() -> str:
    return str(uuid4())


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Event(Input):
    id: str = Field(default_factory=new_id)
    type: str
    producer: str
    occurred_at: str = Field(default_factory=now)
    payload: dict[str, Any]
    schema_version: int = 1

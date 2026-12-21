from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class ContextUnit(str, Enum):
    COUNT = "count"
    TIME = "msec"  # time in milliseconds
    MEMORY = "memory"  # memory in bytes
    DISK = "disk"  # disk in bytes


class MeasurementDefinition(BaseModel):
    name: str
    description: str
    dimensions: list[str] = Field(default_factory=list)
    unit: ContextUnit

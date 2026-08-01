from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class FailureType(str, Enum):
    UPSTREAM_DEPENDENCY = "upstream_dependency"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    PERMISSION_ERROR = "permission_error"
    RUNTIME_ERROR = "runtime_error"
    UNKNOWN = "unknown"


class ConfidenceLevel(str, Enum):
    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"


class TicketInput(BaseModel):
    ticket_id: str = Field(min_length=1, max_length=100)
    job_name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=20_000)
    log_excerpt: str = Field(min_length=1, max_length=20_000)
    script_name: str | None = Field(default=None, max_length=255)


class InvestigationResponse(BaseModel):
    request_id: str
    ticket_id: str
    job_name: str
    failure_type: FailureType
    root_cause: str
    recommended_actions: list[str]
    confidence: ConfidenceLevel
    evidence: dict[str, Any] = Field(default_factory=dict)
    analysis: str | None = None
    sources_checked: list[str] = Field(default_factory=list)

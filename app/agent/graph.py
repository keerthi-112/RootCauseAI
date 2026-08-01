"""Explicit, testable investigation workflow.

The workflow intentionally keeps external retrieval separate from analysis so callers can
see exactly which evidence informed a recommendation.
"""

from dataclasses import dataclass
from typing import Any

from app.agent.nodes import InvestigationService


@dataclass
class InvestigationRequest:
    ticket_id: str
    job_name: str
    description: str
    log_excerpt: str
    script_name: str | None = None


async def run_investigation(service: InvestigationService, request: InvestigationRequest) -> dict[str, Any]:
    return await service.investigate(request)

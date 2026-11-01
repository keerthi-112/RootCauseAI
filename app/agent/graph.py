"""LangGraph workflow for gathering incident evidence and producing recommendations."""

import asyncio
import uuid
from dataclasses import dataclass
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agent.nodes import InvestigationService, classify_failure
from app.models.schema import FailureType


@dataclass
class InvestigationRequest:
    ticket_id: str
    job_name: str
    description: str
    log_excerpt: str
    script_name: str | None = None


class InvestigationState(TypedDict, total=False):
    request: InvestigationRequest
    failure_type: FailureType
    historical: list[dict[str, Any]]
    github_file: dict[str, str] | None
    jira_issues: list[dict[str, str]]
    analysis: str | None
    result: dict[str, Any]


def build_investigation_graph(service: InvestigationService):
    async def classify(state: InvestigationState) -> dict[str, Any]:
        request = state["request"]
        return {
            "failure_type": classify_failure(f"{request.description}\n{request.log_excerpt}")
        }

    async def retrieve_history(state: InvestigationState) -> dict[str, Any]:
        request = state["request"]
        query = f"{request.job_name} {request.description} {request.log_excerpt}"
        return {"historical": service.incidents.search(query)}

    async def retrieve_external(state: InvestigationState) -> dict[str, Any]:
        request = state["request"]
        github_file, jira_issues = await asyncio.gather(
            service.github.fetch_file(request.script_name),
            service.jira.search(request.job_name),
        )
        return {"github_file": github_file, "jira_issues": jira_issues}

    async def analyze(state: InvestigationState) -> dict[str, Any]:
        request = state["request"]
        analysis = await service._optional_llm_analysis(
            request,
            state["failure_type"],
            state["historical"],
            state["github_file"],
            state["jira_issues"],
        )
        return {"analysis": analysis}

    async def recommend(state: InvestigationState) -> dict[str, Any]:
        request = state["request"]
        failure_type = state["failure_type"]
        historical = state["historical"]
        github_file = state["github_file"]
        jira_issues = state["jira_issues"]
        analysis = state.get("analysis")
        root_cause, actions, confidence = service._recommend(
            failure_type, historical, analysis
        )

        sources = ["local synthetic incident corpus"]
        if github_file:
            sources.append("GitHub repository")
        if service.jira.configured:
            sources.append("Jira")
        return {
            "result": {
                "request_id": str(uuid.uuid4()),
                "ticket_id": request.ticket_id,
                "job_name": request.job_name,
                "failure_type": failure_type,
                "root_cause": root_cause,
                "recommended_actions": actions,
                "confidence": confidence,
                "analysis": analysis,
                "sources_checked": sources,
                "evidence": {
                    "historical_incidents": [
                        {"id": item["id"], "summary": item["summary"]}
                        for item in historical
                    ],
                    "github_file": github_file["path"] if github_file else None,
                    "jira_issues": jira_issues,
                },
            }
        }

    workflow = StateGraph(InvestigationState)
    workflow.add_node("classify", classify)
    workflow.add_node("retrieve_history", retrieve_history)
    workflow.add_node("retrieve_external", retrieve_external)
    workflow.add_node("analyze", analyze)
    workflow.add_node("recommend", recommend)
    workflow.add_edge(START, "classify")
    workflow.add_edge("classify", "retrieve_history")
    workflow.add_edge("retrieve_history", "retrieve_external")
    workflow.add_conditional_edges(
        "retrieve_external",
        lambda _state: "analyze" if service.llm_enabled else "recommend",
        {"analyze": "analyze", "recommend": "recommend"},
    )
    workflow.add_edge("analyze", "recommend")
    workflow.add_edge("recommend", END)
    return workflow.compile()


async def run_investigation(service: InvestigationService, request: InvestigationRequest) -> dict[str, Any]:
    return await service.investigate(request)

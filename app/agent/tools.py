"""Configuration, local data, and narrowly scoped external clients."""

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import yaml


ROOT = Path(__file__).resolve().parents[2]


def load_config(path: str = "config.yaml") -> dict[str, Any]:
    config_path = Path(path)
    if not config_path.is_absolute():
        config_path = ROOT / config_path
    with config_path.open(encoding="utf-8") as file:
        return yaml.safe_load(file) or {}


class IncidentRepository:
    def __init__(self, path: str) -> None:
        self.path = ROOT / path

    def search(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        incidents = json.loads(self.path.read_text(encoding="utf-8"))
        terms = {term for term in query.lower().split() if len(term) > 2}
        ranked: list[tuple[int, dict[str, Any]]] = []
        for incident in incidents:
            text = " ".join(str(value) for value in incident.values()).lower()
            score = sum(term in text for term in terms)
            if score:
                ranked.append((score, incident))
        return [incident for _, incident in sorted(ranked, key=lambda item: item[0], reverse=True)[:limit]]


class MCPHTTPClient:
    def __init__(self, url: str, token: str = "") -> None:
        self.url = url
        self.token = token
        parsed_url = urlsplit(url)
        if not parsed_url.hostname or parsed_url.username or parsed_url.password:
            raise ValueError("MCP server URL must include a hostname and no embedded credentials")
        if parsed_url.scheme != "https" and not (
            parsed_url.scheme == "http" and parsed_url.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("MCP server URLs must use HTTPS (HTTP is allowed only for localhost)")

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        headers = {"Authorization": f"Bearer {self.token}"} if self.token else None
        async with streamablehttp_client(self.url, headers=headers) as streams:
            read_stream, write_stream = streams[:2]
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                tool = next((item for item in tools if item.name == name), None)
                if tool is None:
                    available = ", ".join(item.name for item in tools)
                    raise RuntimeError(
                        f"MCP tool '{name}' is not available at {self.url}. Available tools: {available}"
                    )

                tool_arguments = self._arguments_for_tool(tool.inputSchema or {}, arguments)
                result = await session.call_tool(name, tool_arguments)
                if result.isError:
                    raise RuntimeError(f"MCP tool '{name}' returned an error")

                structured = getattr(result, "structuredContent", None)
                if structured is None:
                    structured = getattr(result, "structured_content", None)
                if structured is not None:
                    return structured
                return "\n".join(
                    item.text for item in result.content if getattr(item, "type", None) == "text"
                )

    @staticmethod
    def _arguments_for_tool(schema: dict[str, Any], arguments: dict[str, Any]) -> dict[str, Any]:
        properties = schema.get("properties")
        supported = set(properties) if isinstance(properties, dict) else arguments.keys()
        tool_arguments = {key: value for key, value in arguments.items() if key in supported}
        missing = set(schema.get("required") or []) - tool_arguments.keys()
        if missing:
            missing_names = ", ".join(sorted(missing))
            raise RuntimeError(
                f"MCP tool requires unsupported arguments: {missing_names}. "
                "Choose a compatible tool or adjust the integration configuration."
            )
        return tool_arguments


class GitHubClient:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.token = os.getenv("GITHUB_TOKEN")
        self.mcp_url = os.getenv("GITHUB_MCP_URL", "").strip()
        self.mcp_client = (
            MCPHTTPClient(self.mcp_url, os.getenv("GITHUB_MCP_TOKEN", ""))
            if self.mcp_url
            else None
        )
        self.mcp_tool = os.getenv("GITHUB_MCP_TOOL", "get_file_contents")

    async def fetch_file(self, file_name: str | None) -> dict[str, str] | None:
        if not file_name:
            return None
        owner = self.config.get("owner")
        repository = self.config.get("repository")
        branch = self.config.get("branch", "main")
        base_path = self.config.get("path", "").strip("/")
        if not owner or not repository:
            return None
        path = "/".join(part for part in (base_path, file_name.lstrip("/")) if part)
        if self.mcp_client:
            result = await self.mcp_client.call_tool(
                self.mcp_tool,
                {
                    "owner": owner,
                    "repo": repository,
                    "repository": repository,
                    "path": path,
                    "file_path": path,
                    "ref": branch,
                    "branch": branch,
                },
            )
            if isinstance(result, dict):
                content = result.get("content", result.get("text", json.dumps(result)))
                returned_path = result.get("path", path)
            else:
                content = result
                returned_path = path
            return {"path": str(returned_path), "content": str(content)[:12_000]}

        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        url = f"https://api.github.com/repos/{owner}/{repository}/contents/{path}"
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(url, params={"ref": branch}, headers=headers)
        except httpx.HTTPError:
            return None
        if response.status_code == 404:
            return None
        response.raise_for_status()
        payload = response.json()
        if payload.get("encoding") != "base64":
            return None
        import base64
        content = base64.b64decode(payload["content"]).decode("utf-8", errors="replace")
        return {"path": path, "content": content[:12_000]}


class JiraClient:
    def __init__(self, config: dict[str, Any]) -> None:
        self.project_key = config.get("project_key", "")
        self.limit = int(config.get("search_limit", 3))
        self.url = os.getenv("JIRA_URL", "").rstrip("/")
        self.email = os.getenv("JIRA_EMAIL", "")
        self.token = os.getenv("JIRA_API_TOKEN", "")
        self.mcp_url = os.getenv("JIRA_MCP_URL", "").strip()
        self.mcp_client = (
            MCPHTTPClient(self.mcp_url, os.getenv("JIRA_MCP_TOKEN", ""))
            if self.mcp_url
            else None
        )
        self.mcp_tool = os.getenv("JIRA_MCP_TOOL", "search_issues")
        self.mcp_cloud_id = os.getenv("JIRA_MCP_CLOUD_ID", "")

    @property
    def configured(self) -> bool:
        return bool(
            self.project_key
            and (self.mcp_client or (self.url and self.email and self.token))
        )

    async def search(self, job_name: str) -> list[dict[str, str]]:
        if self.mcp_client:
            escaped = job_name.replace('"', '\\"')
            jql = f'project = "{self.project_key}" AND text ~ "\\\"{escaped}\\\"" ORDER BY updated DESC'
            result = await self.mcp_client.call_tool(
                self.mcp_tool,
                {
                    "project": self.project_key,
                    "project_key": self.project_key,
                    "projectKey": self.project_key,
                    "cloudId": self.mcp_cloud_id,
                    "cloud_id": self.mcp_cloud_id,
                    "query": job_name,
                    "search_query": job_name,
                    "jql": jql,
                    "limit": self.limit,
                    "maxResults": self.limit,
                    "max_results": self.limit,
                },
            )
            return self._normalize_mcp_issues(result)

        if not self.configured:
            return []
        escaped = job_name.replace('"', '\\"')
        jql = f'project = "{self.project_key}" AND text ~ "\\\"{escaped}\\\"" ORDER BY updated DESC'
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.get(
                    f"{self.url}/rest/api/3/search/jql",
                    params={"jql": jql, "maxResults": self.limit, "fields": "summary,status,description"},
                    auth=(self.email, self.token),
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError:
            return []
        if response.status_code >= 400:
            return []
        return [
            {"key": issue.get("key", ""), "summary": issue.get("fields", {}).get("summary", ""),
             "status": (issue.get("fields", {}).get("status") or {}).get("name", "")}
            for issue in response.json().get("issues", [])
        ]

    @staticmethod
    def _normalize_mcp_issues(result: Any) -> list[dict[str, str]]:
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except json.JSONDecodeError:
                return [{"key": "", "summary": result[:2_000], "status": ""}] if result else []
        if isinstance(result, dict):
            result = result.get("issues", result.get("results", [result]))
        if not isinstance(result, list):
            raise RuntimeError("Jira MCP search returned an unsupported result format")
        normalized = []
        for issue in result:
            if not isinstance(issue, dict):
                continue
            fields = issue.get("fields") or {}
            status = fields.get("status", issue.get("status", ""))
            normalized.append(
                {
                    "key": str(issue.get("key", "")),
                    "summary": str(fields.get("summary", issue.get("summary", ""))),
                    "status": str(status.get("name", "") if isinstance(status, dict) else status),
                }
            )
        return normalized

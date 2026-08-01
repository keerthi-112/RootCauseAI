"""Configuration, local data, and narrowly scoped external clients."""

import json
import os
from pathlib import Path
from typing import Any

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


class GitHubClient:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.token = os.getenv("GITHUB_TOKEN")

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

    @property
    def configured(self) -> bool:
        return bool(self.url and self.email and self.token and self.project_key)

    async def search(self, job_name: str) -> list[dict[str, str]]:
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

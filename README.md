# RootCauseAI

RootCauseAI is a portfolio project that triages **synthetic** batch-processing incidents. It combines deterministic classification, local retrieval, and optional GitHub, Jira, and OpenAI enrichment. It is not an automated remediation system and must not be used with production secrets.

## Architecture

`Browser → FastAPI → LangGraph investigation workflow → local synthetic corpus / optional GitHub / optional Jira → optional LangChain/OpenAI analysis`

LangGraph orchestrates classification, evidence retrieval, optional analysis, and recommendations. Local history, GitHub, and Jira evidence are gathered before analysis; independent external lookups run concurrently. LangChain supplies the prompt/model chain for optional OpenAI analysis.

The deterministic path always works without external credentials. External integrations are opt-in through `.env` and never block the local demo.

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload
```

Open `http://localhost:8000`. API docs are available at `http://localhost:8000/docs`.

Run checks:

```powershell
python scripts/create_sample_data.py
pytest
```

## Portfolio deployment

This project can be deployed as a public synthetic-data demo. It is not intended
to receive production logs, personal data, or credentials.

```powershell
docker compose up --build
```

The Docker image deliberately excludes `.env`, Git metadata, local virtual
environments, tests, and fixture tooling. For a hosted deployment, configure
environment variables through the hosting provider's secret settings rather
than copying a local `.env` file. The frontend and API are served from the same
origin, so `ALLOWED_ORIGINS` may remain empty. Set it to a comma-separated list
of exact origins only if you host the frontend separately.

## Configuration

All non-secret defaults are in [`config.yaml`](config.yaml). Copy `.env.example` to `.env` for optional integrations:

- `GITHUB_TOKEN` for private GitHub repositories or higher rate limits.
- Jira variables for live related-ticket search.
- `OPENAI_API_KEY` plus `llm.enabled: true` for optional model-generated analysis.
- `OPENAI_MODEL` to override the configured model for the LangChain/OpenAI analysis chain.
- `APP_API_KEY` to protect the API when deploying; set `security.api_key_required: true` as well.

For a customer deployment using MCP, the customer supplies the endpoint URLs, tool names, and credentials for their own Jira/GitHub tenant. The app forwards only the required read/search calls to those configured servers. Store tokens in the hosting platform's secret manager and inject them as environment variables; do not put production credentials in `.env`, `config.yaml`, or Git. Use Streamable HTTP MCP endpoints over HTTPS (HTTP is accepted only for localhost testing). If an MCP URL is unset, the existing direct API integration remains available. `GITHUB_MCP_TOOL` and `JIRA_MCP_TOOL` select server tool names; defaults are `get_file_contents` and `search_issues`. Set `JIRA_MCP_CLOUD_ID` if the Jira server requires it.

## Security and limitations

- The app accepts only incident text; do not submit credentials or sensitive production logs.
- It does not execute scripts, shell commands, or remediation actions.
- The edge fixture server is bound to localhost and accepts only validated log filenames.
- Local retrieval is keyword based and the bundled corpus is intentionally synthetic.
- LLM output is optional, treated as advisory, and constrained by deterministic evidence.

## Project quality

The repository includes unit/API tests, GitHub Actions CI, Docker support, and a minimal dependency list. See the code for explicit source attribution in every investigation response.

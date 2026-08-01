import hmac
import logging
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.agent.graph import InvestigationRequest, run_investigation
from app.agent.nodes import InvestigationService
from app.agent.tools import load_config
from app.models.schema import InvestigationResponse, TicketInput

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)
CONFIG = load_config()


def allowed_origins() -> list[str]:
    configured = os.getenv("ALLOWED_ORIGINS")
    if configured is None:
        return CONFIG["app"].get("allowed_origins", [])
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.config = CONFIG
    app.state.service = InvestigationService(CONFIG)
    yield


app = FastAPI(title="RootCauseAI", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    max_request_bytes = int(CONFIG["security"].get("max_request_bytes", 50_000))
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            request_bytes = int(content_length)
        except ValueError:
            return Response(status_code=status.HTTP_400_BAD_REQUEST, content="Invalid Content-Length header")
        if request_bytes > max_request_bytes:
            return Response(status_code=status.HTTP_413_CONTENT_TOO_LARGE, content="Request body too large")

    request.state.request_id = str(uuid.uuid4())
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


def require_api_key(x_api_key: str | None) -> None:
    if not CONFIG["security"].get("api_key_required", False):
        return
    expected = os.getenv("APP_API_KEY")
    if not expected or not hmac.compare_digest(x_api_key or "", expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "healthy"}


@app.get("/ready")
async def readiness(request: Request) -> dict[str, str]:
    incidents_file = request.app.state.service.incidents.path
    if not incidents_file.is_file():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Incident corpus is unavailable")
    return {"status": "ready"}


@app.post("/api/v1/investigations", response_model=InvestigationResponse)
async def investigate(ticket: TicketInput, request: Request, x_api_key: str | None = Header(default=None)):
    require_api_key(x_api_key)
    try:
        result = await run_investigation(
            request.app.state.service,
            InvestigationRequest(ticket.ticket_id, ticket.job_name, ticket.description, ticket.log_excerpt, ticket.script_name),
        )
        return result
    except Exception:
        request_id = request.state.request_id
        logger.exception("Investigation failed request_id=%s ticket_id=%s", request_id, ticket.ticket_id)
        raise HTTPException(status_code=500, detail=f"Investigation failed; inspect server logs for request ID {request_id}.")


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[1] / "static", html=True), name="static")

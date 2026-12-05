"""FastAPI entrypoint for the Context-Aware Civic & Emergency Triage Assistant."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from schemas import TriageRequest, TriageResponse
from triage_engine import DISCLAIMER, run_triage

BASE_DIR = Path(__file__).resolve().parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("civic-triage")

app = FastAPI(title="Context-Aware Civic & Emergency Triage Assistant", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Attach conservative security headers to every response."""
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Return compact validation errors without echoing user input."""
    errors = [
        {"field": ".".join(str(p) for p in e.get("loc", [])[1:]) or "body",
         "message": str(e.get("msg", "Invalid value")).replace("Value error, ", "")}
        for e in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"error": "Invalid input", "details": errors})


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    """Never leak stack traces to clients."""
    logger.exception("Unhandled error")
    return JSONResponse(status_code=500, content={"error": "Internal error. If this is an emergency, call 112."})


@app.get("/")
async def index(request: Request):
    """Serve the single-page UI."""
    return templates.TemplateResponse(request, "index.html", {"disclaimer": DISCLAIMER})


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe for Cloud Run."""
    return {"status": "ok"}


@app.post("/api/triage", response_model=TriageResponse)
async def triage(payload: TriageRequest) -> TriageResponse:
    """Run context-aware triage (rules first, optional Gemini enrichment)."""
    return await run_triage(payload)

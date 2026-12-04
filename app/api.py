import base64
import binascii
import logging
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from app import db
from app.auth import (
    LOGIN_THROTTLE,
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE_SECONDS,
    issue_session_token,
    secret_matches,
    session_token_is_valid,
)
from app.config import get_settings
from app.graph import run_analysis
from app.models import LocationInput

logger = logging.getLogger("trip_agent.api")

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"
STATIC_DIR = BASE_DIR / "static"
# CA ownership proofs (ZeroSSL), created on the VPS and deleted after issuance.
ACME_PROOF_DIR = BASE_DIR.parent / "acme"

app = FastAPI(title="Truck Load Analyzer", version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _cors_origins() -> list[str]:
    raw = get_settings().allowed_origins
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


# Cross-site access for the standalone UI (Vercel). The page sends the API
# secret as "Authorization: Bearer", so no cookies are involved and
# allow_credentials stays off. With an empty ALLOWED_ORIGINS no CORS
# headers are emitted and the API behaves exactly as before.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)


@app.get("/.well-known/pki-validation/{proof_name}", include_in_schema=False, response_model=None)
async def pki_validation_proof(proof_name: str) -> FileResponse | JSONResponse:
    """Serve a CA ownership proof file from the gitignored ``acme/`` directory.

    ZeroSSL validates IP certificates over plain HTTP (no DNS TXT is possible),
    so the proof file is created on the VPS, validated, and deleted again.
    """
    if not proof_name or ".." in proof_name:
        return JSONResponse(status_code=404, content={})
    proof_file = ACME_PROOF_DIR / ".well-known" / "pki-validation" / proof_name
    if not proof_file.is_file() or proof_file.name != proof_name:
        return JSONResponse(status_code=404, content={})
    return FileResponse(proof_file, media_type="text/plain")


class AnalyzeRequest(BaseModel):
    images_base64: list[str] = Field(default_factory=list)
    image_base64: str | None = None
    location: LocationInput | str
    offered_price: float | None = Field(default=None, ge=0)


def _cookie_secure(request: Request) -> bool:
    return request.url.scheme == "https"


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _is_authorized(request: Request, secret: str) -> bool:
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not token:
        token = request.headers.get("x-api-key", "")
    if token and secret_matches(token, secret):
        return True
    return session_token_is_valid(
        request.cookies.get(SESSION_COOKIE_NAME), secret
    )


def _authorize(request: Request) -> None:
    secret = get_settings().api_secret
    if not secret:
        return
    if not _is_authorized(request, secret):
        raise HTTPException(status_code=401, detail="Invalid or missing API credentials.")


def _detect_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _decode_base64(value: str) -> bytes:
    raw = value.split(",", 1)[1] if value.startswith("data:") and "," in value else value
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid base64 image: {exc}") from exc


def _as_location(value: LocationInput | str | None) -> LocationInput:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise HTTPException(status_code=422, detail="location is required.")
    if isinstance(value, str):
        return LocationInput(text=value)
    return value


@app.get("/", include_in_schema=False, response_model=None)
async def index(request: Request) -> FileResponse | RedirectResponse:
    settings = get_settings()
    if settings.api_secret and not session_token_is_valid(
        request.cookies.get(SESSION_COOKIE_NAME), settings.api_secret
    ):
        return RedirectResponse(url="/login", status_code=303)
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/login", include_in_schema=False, response_model=None)
async def login_page(request: Request) -> FileResponse | RedirectResponse:
    settings = get_settings()
    if not settings.api_secret:
        return RedirectResponse(url="/", status_code=303)
    if session_token_is_valid(
        request.cookies.get(SESSION_COOKIE_NAME), settings.api_secret
    ):
        return RedirectResponse(url="/", status_code=303)
    return FileResponse(WEB_DIR / "login.html", headers={"Cache-Control": "no-store"})


@app.post("/auth/login", include_in_schema=False, response_model=None)
async def login(request: Request, secret: str = Form(...)) -> RedirectResponse:
    settings = get_settings()
    if not settings.api_secret:
        return RedirectResponse(url="/", status_code=303)

    client = _client_key(request)
    if LOGIN_THROTTLE.is_blocked(client):
        return RedirectResponse(url="/login?error=rate", status_code=303)

    if not secret_matches(secret, settings.api_secret):
        LOGIN_THROTTLE.record_failure(client)
        return RedirectResponse(url="/login?error=invalid", status_code=303)

    LOGIN_THROTTLE.reset(client)
    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=issue_session_token(settings.api_secret),
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(request),
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/auth/logout", include_in_schema=False, response_model=None)
async def logout() -> RedirectResponse:
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/info")
async def info() -> dict:
    return {
        "name": "Truck Load Analyzer",
        "ui": "/",
        "login": "/login",
        "endpoints": {
            "POST /analyze": "JSON body with images_base64, location and optional offered_price",
            "POST /analyze (image/*)": "Raw image body with ?location= and optional ?offered_price=",
            "GET /history": "Recent stored analyses (limit query param)",
            "GET /analyses/{id}": "Full stored analysis by id",
            "GET /health": "Provider configuration status",
            "GET /info": "This endpoint index",
        },
    }


@app.get("/health")
async def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "providers": {
            "gemini": bool(settings.gemini_key),
            "geoapify": bool(settings.geoapify_api_key),
            "eia": bool(settings.eia_api_key),
            "freight_datawatch": bool(settings.freight_datawatch_api_key),
            "nws": True,
        },
        "model": settings.gemini_model,
        "max_images": settings.max_images_per_analysis,
        "api_auth": bool(settings.api_secret),
    }


@app.get("/history")
async def history(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    _authorize(request)
    return {"analyses": await db.list_analyses(limit)}


@app.get("/analyses/{analysis_id}")
async def analysis_detail(request: Request, analysis_id: str) -> dict:
    _authorize(request)
    item = await db.get_analysis(analysis_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    return item


@app.post("/analyze")
async def analyze(
    request: Request,
    location: str | None = Query(default=None),
    offered_price: float | None = Query(default=None, ge=0),
):
    _authorize(request)
    settings = get_settings()
    content_type = (request.headers.get("content-type") or "").lower()

    images: list[bytes] = []
    mime_types: list[str] = []
    parsed_location: LocationInput | str | None = location

    if content_type.startswith("application/json"):
        try:
            payload = AnalyzeRequest.model_validate(await request.json())
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        encoded = list(payload.images_base64)
        if payload.image_base64:
            encoded.insert(0, payload.image_base64)
        images = [_decode_base64(value) for value in encoded]
        mime_types = [_detect_mime(data) for data in images]
        parsed_location = payload.location
        if payload.offered_price is not None:
            offered_price = payload.offered_price
    elif content_type.startswith("image/"):
        raw = await request.body()
        if not raw:
            raise HTTPException(status_code=400, detail="Empty image body.")
        images = [raw]
        mime_types = [content_type.split(";")[0].strip()]
    else:
        raise HTTPException(
            status_code=415,
            detail="Use application/json or send a raw image/* body.",
        )

    if not images:
        raise HTTPException(status_code=422, detail="At least one screenshot is required.")
    if len(images) > settings.max_images_per_analysis:
        raise HTTPException(
            status_code=422,
            detail=f"Too many screenshots (max {settings.max_images_per_analysis}).",
        )

    logger.info("analyze: %d image(s), location=%s", len(images), parsed_location)
    try:
        state = await run_analysis(
            interface="rest",
            images=images,
            image_mime_types=mime_types,
            current_location=_as_location(parsed_location),
            offered_price=offered_price,
        )
    except Exception as exc:  # unexpected provider or graph failure
        logger.exception("analyze: graph failed")
        raise HTTPException(status_code=502, detail=f"Analysis failed: {exc}") from exc

    if state.get("error"):
        logger.warning("analyze: stopped: %s", state["error"])
        raise HTTPException(status_code=422, detail=state["error"])

    return JSONResponse(content=state["output"])

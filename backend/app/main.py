from collections import defaultdict, deque
from contextlib import asynccontextmanager
import os
import time
from typing import AsyncIterator
from uuid import uuid4

from dotenv import load_dotenv
import httpx

load_dotenv()
from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse, Response

from backend.app.providers.gemini import GeminiClient
from backend.app.providers.open_meteo import (
    ForecastResult,
    GeocodingResult,
    OpenMeteoProvider,
    ProviderError,
    ProviderInvalidResponse,
    ProviderRateLimited,
    ProviderTimeout,
)
from backend.app.providers.sarvam import (
    SarvamClient,
    SarvamError,
    SarvamRateLimited,
    SarvamTimeout,
    SarvamUnconfigured,
)
from backend.app.schemas.chat import (
    ChatError,
    ChatErrorDetail,
    ChatRequest,
    ChatServiceError,
    LanguageCode,
)
from backend.app.services.chat import ChatService


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    timeout = httpx.Timeout(connect=3.0, read=10.0, write=5.0, pool=3.0)
    gemini_timeout = httpx.Timeout(connect=3.0, read=8.0, write=5.0, pool=3.0)
    sarvam_timeout = httpx.Timeout(connect=3.0, read=15.0, write=10.0, pool=3.0)
    async with (
        httpx.AsyncClient(timeout=timeout) as client,
        httpx.AsyncClient(timeout=gemini_timeout) as gemini_http,
        httpx.AsyncClient(timeout=sarvam_timeout) as sarvam_http,
    ):
        app.state.open_meteo = OpenMeteoProvider(client)
        app.state.gemini = GeminiClient(gemini_http)
        app.state.sarvam = SarvamClient(sarvam_http)
        yield


app = FastAPI(title="Weather Chatbot API", version="1.0.0", lifespan=lifespan)

if os.getenv("WEATHER_FORCE_HTTPS", "false").strip().lower() == "true":
    app.add_middleware(HTTPSRedirectMiddleware)

trusted_hosts = [
    host.strip()
    for host in os.getenv("WEATHER_TRUSTED_HOSTS", "").split(",")
    if host.strip()
]
if trusted_hosts:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted_hosts)

allowed_origins = [
    origin.strip()
    for origin in os.getenv("WEATHER_CORS_ORIGINS", "http://localhost:3000").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Accept"],
)

MAX_REQUEST_BYTES = int(os.getenv("WEATHER_MAX_REQUEST_BYTES", "32768"))
MAX_STT_REQUEST_BYTES = 2 * 1024 * 1024
RATE_LIMIT_PER_MINUTE = int(os.getenv("WEATHER_RATE_LIMIT_PER_MINUTE", "60"))
CHAT_RATE_LIMIT_PER_MINUTE = int(os.getenv("WEATHER_CHAT_RATE_LIMIT_PER_MINUTE", "30"))
_rate_limit_buckets: dict[str, deque[float]] = defaultdict(deque)
_chat_rate_limit_buckets: dict[str, deque[float]] = defaultdict(deque)


@app.middleware("http")
async def request_guards_and_headers(request: Request, call_next):
    request_id = str(uuid4())
    request.state.request_id = request_id

    max_bytes = (
        MAX_STT_REQUEST_BYTES
        if request.url.path == "/api/v1/speech/stt"
        else MAX_REQUEST_BYTES
    )
    if max_bytes > 0:
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > max_bytes:
                    error = ChatError(
                        request_id=request_id,
                        error=ChatErrorDetail(
                            code="PAYLOAD_TOO_LARGE",
                            message="The request body exceeds the maximum allowed size.",
                        ),
                    )
                    return JSONResponse(
                        status_code=413,
                        content=error.model_dump(mode="json"),
                        headers={"X-Request-ID": request_id},
                    )
            except ValueError:
                pass

    if RATE_LIMIT_PER_MINUTE > 0 and request.url.path != "/api/v1/health":
        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        bucket = _rate_limit_buckets[client_ip]
        while bucket and now - bucket[0] >= 60.0:
            bucket.popleft()
        if len(bucket) >= RATE_LIMIT_PER_MINUTE:
            error = ChatError(
                request_id=request_id,
                error=ChatErrorDetail(
                    code="RATE_LIMITED",
                    message="Too many requests. Please wait a moment and try again.",
                ),
            )
            return JSONResponse(
                status_code=429,
                content=error.model_dump(mode="json"),
                headers={"X-Request-ID": request_id, "Retry-After": "60"},
            )
        bucket.append(now)

    if CHAT_RATE_LIMIT_PER_MINUTE > 0 and request.url.path in {
        "/api/v1/chat",
        "/api/v1/speech/stt",
        "/api/v1/speech/tts",
    }:
        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        chat_bucket = _chat_rate_limit_buckets[client_ip]
        while chat_bucket and now - chat_bucket[0] >= 60.0:
            chat_bucket.popleft()
        if len(chat_bucket) >= CHAT_RATE_LIMIT_PER_MINUTE:
            error = ChatError(
                request_id=request_id,
                error=ChatErrorDetail(
                    code="RATE_LIMITED",
                    message="Too many chat or voice requests. Please wait a moment and try again.",
                ),
            )
            return JSONResponse(
                status_code=429,
                content=error.model_dump(mode="json"),
                headers={"X-Request-ID": request_id, "Retry-After": "60"},
            )
        chat_bucket.append(now)

    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    error = ChatError(
        request_id=request.state.request_id,
        error=ChatErrorDetail(
            code="INVALID_REQUEST", message="The request payload is invalid."
        ),
    )
    return JSONResponse(status_code=422, content=error.model_dump())


class LocationResult(BaseModel):
    results: list[GeocodingResult]


def _error_response(
    request: Request, status_code: int, code: str, message: str
) -> JSONResponse:
    error = ChatError(
        request_id=request.state.request_id,
        error=ChatErrorDetail(code=code, message=message),
    )
    return JSONResponse(status_code=status_code, content=error.model_dump(mode="json"))


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/chat")
async def chat(request: Request, body: ChatRequest):
    service = ChatService(
        request.app.state.open_meteo,
        getattr(request.app.state, "gemini", None),
    )
    try:
        response = await service.respond(
            body, request_id=request.state.request_id
        )
        return response
    except ChatServiceError as exc:
        error = ChatError(
            request_id=request.state.request_id,
            error=ChatErrorDetail(
                code=exc.code,
                message=exc.message,
                candidates=exc.candidates,
            ),
        )
        return JSONResponse(
            status_code=exc.status_code, content=error.model_dump(mode="json")
        )


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    language: LanguageCode = "en"


@app.post("/api/v1/speech/stt")
async def speech_to_text(
    request: Request,
    audio: UploadFile = File(...),
    language: LanguageCode = Form(default="en"),
):
    sarvam: SarvamClient | None = getattr(request.app.state, "sarvam", None)
    if sarvam is None:
        return _error_response(request, 503, "SPEECH_UNAVAILABLE", "Speech service is unavailable.")

    audio_bytes = await audio.read()
    if len(audio_bytes) > MAX_STT_REQUEST_BYTES:
        return _error_response(
            request, 413, "PAYLOAD_TOO_LARGE", "Audio recording exceeds 2 MB limit."
        )

    try:
        text, detected_lang = await sarvam.transcribe(
            audio_bytes=audio_bytes,
            filename=audio.filename or "recording.webm",
            content_type=audio.content_type or "audio/webm",
            language=language,
        )
        return {"text": text, "language": detected_lang}
    except SarvamUnconfigured as exc:
        return _error_response(request, 503, "SPEECH_UNAVAILABLE", str(exc))
    except SarvamRateLimited as exc:
        return _error_response(request, 429, "PROVIDER_RATE_LIMITED", str(exc))
    except SarvamTimeout as exc:
        return _error_response(request, 504, "PROVIDER_TIMEOUT", str(exc))
    except SarvamError as exc:
        return _error_response(request, 502, "SPEECH_FAILED", str(exc))


@app.post("/api/v1/speech/tts")
async def text_to_speech(request: Request, body: TtsRequest):
    sarvam: SarvamClient | None = getattr(request.app.state, "sarvam", None)
    if sarvam is None:
        return _error_response(request, 503, "SPEECH_UNAVAILABLE", "Speech service is unavailable.")

    try:
        audio_bytes, media_type = await sarvam.synthesize(
            text=body.text, language=body.language
        )
        return Response(content=audio_bytes, media_type=media_type)
    except SarvamUnconfigured as exc:
        return _error_response(request, 503, "SPEECH_UNAVAILABLE", str(exc))
    except SarvamRateLimited as exc:
        return _error_response(request, 429, "PROVIDER_RATE_LIMITED", str(exc))
    except SarvamTimeout as exc:
        return _error_response(request, 504, "PROVIDER_TIMEOUT", str(exc))
    except SarvamError as exc:
        return _error_response(request, 502, "SPEECH_FAILED", str(exc))


@app.get("/api/v1/locations/search", response_model=LocationResult)
async def search_locations(
    request: Request,
    name: str = Query(min_length=2, max_length=100),
    count: int = Query(default=10, ge=1, le=100),
    country_code: str | None = Query(default=None, min_length=2, max_length=2),
):
    provider: OpenMeteoProvider = request.app.state.open_meteo
    try:
        results = await provider.search_places(
            name, count=count, country_code=country_code
        )
    except ValueError as exc:
        return _error_response(request, 422, "INVALID_REQUEST", str(exc))
    except ProviderRateLimited as exc:
        return _error_response(request, 429, "PROVIDER_RATE_LIMITED", str(exc))
    except ProviderTimeout as exc:
        return _error_response(request, 504, "PROVIDER_TIMEOUT", str(exc))
    except ProviderInvalidResponse as exc:
        return _error_response(request, 502, "PROVIDER_INVALID_RESPONSE", str(exc))
    except ProviderError as exc:
        return _error_response(request, 502, "PROVIDER_UNAVAILABLE", str(exc))
    return LocationResult(results=results)


@app.get("/api/v1/weather", response_model=ForecastResult)
async def get_weather(
    request: Request,
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    timezone_name: str = Query(default="auto", alias="timezone", min_length=1, max_length=64),
    forecast_days: int = Query(default=7, ge=1, le=16),
):
    provider: OpenMeteoProvider = request.app.state.open_meteo
    try:
        return await provider.get_forecast(
            latitude,
            longitude,
            timezone_name=timezone_name,
            forecast_days=forecast_days,
        )
    except ValueError as exc:
        return _error_response(request, 422, "INVALID_REQUEST", str(exc))
    except ProviderRateLimited as exc:
        return _error_response(request, 429, "PROVIDER_RATE_LIMITED", str(exc))
    except ProviderTimeout as exc:
        return _error_response(request, 504, "PROVIDER_TIMEOUT", str(exc))
    except ProviderInvalidResponse as exc:
        return _error_response(request, 502, "PROVIDER_INVALID_RESPONSE", str(exc))
    except ProviderError as exc:
        return _error_response(request, 502, "PROVIDER_UNAVAILABLE", str(exc))

from datetime import datetime, timedelta, timezone
import asyncio
import json
from pathlib import Path
import re
from time import monotonic
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .amap import AmapService, AmapServiceError
from .amap_tools import AmapToolService
from .capacity import CapacityGate
from .config import PROJECT_ROOT, Settings, get_settings
from .export import ExportFormat, ExportRenderError, render_itinerary_geojson, render_itinerary_ical, render_itinerary_pdf, render_itinerary_text
from .itinerary import ItineraryPlanner
from .llm import ChatModelClient, ModelClientError, create_model_client
from .minimax import MiniMaxService, MiniMaxServiceError
from .observability import log_http_request
from .rate_limit import SlidingWindowRateLimiter
from .schemas import (
    AssistantChatRequest,
    ChatRequest,
    AuthRegisterRequest,
    AuthSession,
    CityGeocodeRequest,
    CityName,
    ItineraryPlanRequest,
    NarrationSynthesisRequest,
    PlaceFeedbackInput,
    PlaceSearchRequest,
    RouteRequest,
    SavedDraftRequest,
    ShareToken,
    StoredTripId,
    TripInput,
    TripVisualRequest,
    TripTitleUpdate,
    UserPreferencesUpdate,
    WeatherRequest,
    validate_trip,
)
from .storage import SQLiteStore, StorageError, public_itinerary
from .supervisor import TravelSupervisor

VERSION = "0.1.0"
LOCAL_USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
SESSION_COOKIE = "city_travel_session"


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def create_sqlite_store(settings: Settings) -> SQLiteStore:
    return SQLiteStore(
        settings.database_path,
        share_token_secret=settings.share_token_secret.get_secret_value(),
        share_default_hours=settings.share_default_hours,
        idempotency_record_hours=settings.idempotency_record_hours,
        require_share_token_secret=settings.app_env == "production",
    )


def create_app(
    *,
    static_dir: Path | None = None,
    settings: Settings | None = None,
    model_client_factory: Callable[[Settings], ChatModelClient] = create_model_client,
    amap_service_factory: Callable[[Settings], AmapService] = AmapService,
    itinerary_planner_factory: Callable[[Settings], ItineraryPlanner] | None = None,
    storage_factory: Callable[[Settings], SQLiteStore] = create_sqlite_store,
    minimax_service_factory: Callable[[Settings], MiniMaxService] = MiniMaxService,
) -> FastAPI:
    settings = settings or get_settings()
    started_at = monotonic()
    store = storage_factory(settings)
    amap_service = amap_service_factory(settings)
    minimax_service = minimax_service_factory(settings)
    shared_model_client: ChatModelClient | None = None
    rate_limiter = SlidingWindowRateLimiter(window_seconds=settings.rate_limit_window_seconds)
    plan_capacity = CapacityGate(settings.max_concurrent_plans)
    chat_capacity = CapacityGate(settings.max_concurrent_chat_streams)

    def model_client() -> ChatModelClient:
        nonlocal shared_model_client
        if shared_model_client is None:
            shared_model_client = model_client_factory(settings)
        return shared_model_client

    # The supervisor owns conversational intent routing.  It shares the same
    # AMap client and model singleton as the planner, while keeping its own
    # specialist contracts and SSE trace format.
    travel_supervisor = TravelSupervisor(
        settings, amap_service=amap_service, model_client=model_client,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await amap_service.aclose()
        await minimax_service.aclose()
        close_model = getattr(shared_model_client, "aclose", None)
        if callable(close_model):
            await close_model()

    app = FastAPI(title=settings.app_name, version=VERSION, redoc_url=None, lifespan=lifespan)
    if settings.app_env == "production":
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_host_list)

    def client_key(request: Request) -> str:
        if settings.trust_proxy_headers:
            forwarded = request.headers.get("X-Forwarded-For", "").split(",", 1)[0].strip()
            if forwarded:
                return forwarded
        return request.client.host if request.client else "unknown"

    def idempotency_key(request: Request) -> str | None:
        value = request.headers.get("Idempotency-Key", "").strip()
        if not value:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", value):
            raise HTTPException(status_code=400, detail={
                "code": "INVALID_IDEMPOTENCY_KEY",
                "message": "Idempotency-Key must be 8–128 URL-safe characters.",
            })
        return value

    def rate_limit_for(request: Request) -> tuple[str, int] | None:
        if not settings.rate_limit_enabled or not request.url.path.startswith("/api"):
            return None
        if request.url.path in {"/api/health", "/openapi.json"}:
            return None
        if request.url.path in {
            "/api/chat/stream", "/api/assistant/stream",
            "/api/itineraries/plan", "/api/itineraries/plan/stream",
            "/api/multimodal/narration", "/api/multimodal/trip-cover",
        }:
            return "costly", settings.costly_api_rate_limit
        # Bucket by cost category rather than a literal URL. Otherwise an
        # attacker could bypass protection by varying a trip or share token.
        return "standard", settings.api_rate_limit

    def storage_user(request: Request) -> str:
        """Resolve the signed-in account; development header support is legacy only."""
        token = request.cookies.get(SESSION_COOKIE, "")
        if token:
            try:
                resolved = store.session_user(token)
            except StorageError as exc:
                raise HTTPException(status_code=503, detail={"code": exc.code, "message": exc.message}) from exc
            if resolved:
                return resolved[0]
        if settings.app_env not in {"development", "local", "test"}:
            raise HTTPException(status_code=401, detail={
                "code": "AUTH_REQUIRED", "message": "请先登录后再访问自己的行程。",
            })
        user_id = request.headers.get("X-User-ID", "").strip()
        if not LOCAL_USER_ID_PATTERN.fullmatch(user_id):
            raise HTTPException(status_code=400, detail={
                "code": "USER_ID_REQUIRED",
                "message": "请使用有效的本地用户标识访问已保存的数据。",
            })
        try:
            store.ensure_user(user_id)
        except StorageError as exc:
            raise HTTPException(status_code=503, detail={"code": exc.code, "message": exc.message}) from exc
        return user_id

    def set_session(response: Response, token: str) -> None:
        response.set_cookie(
            SESSION_COOKIE, token, httponly=True, samesite="lax",
            secure=settings.app_env not in {"development", "local", "test"},
            max_age=settings.auth_session_hours * 3600, path="/",
        )

    def storage_error(request: Request, exc: StorageError, *, status: int = 503) -> JSONResponse:
        return JSONResponse(status_code=status, content={
            "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
        })

    def capacity_error(request: Request, *, code: str, message: str) -> JSONResponse:
        response = JSONResponse(status_code=429, content={
            "request_id": request.state.request_id, "code": code, "message": message,
            "retry_after_seconds": 5,
        })
        response.headers["Retry-After"] = "5"
        return response

    async def apply_place_feedback_to_request(value: ItineraryPlanRequest, user_id: str) -> ItineraryPlanRequest:
        """Apply only explicit negative/keep feedback as deterministic inputs."""
        if value.trip is None:
            return value
        feedback = await asyncio.to_thread(store.list_place_feedback, user_id=user_id, city=value.trip.city)
        if not feedback:
            return value
        constraints = value.trip.constraints
        negative_names = [item.place_name for item in feedback if item.feedback in {"dislike", "expensive", "far"}]
        kept_ids = [item.place_id for item in feedback if item.feedback == "keep"]
        updated_constraints = constraints.model_copy(update={
            "avoid_places": list(dict.fromkeys([*constraints.avoid_places, *negative_names]))[:6],
            "locked_place_ids": list(dict.fromkeys([*constraints.locked_place_ids, *kept_ids]))[:24],
        })
        return value.model_copy(update={"trip": value.trip.model_copy(update={"constraints": updated_constraints})})

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = str(uuid4())
        request_started = monotonic()
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                request_size = int(content_length)
            except ValueError:
                request_size = settings.max_request_body_bytes + 1
            if request_size > settings.max_request_body_bytes:
                return JSONResponse(status_code=413, content={
                    "request_id": request.state.request_id,
                    "code": "REQUEST_TOO_LARGE",
                    "message": "请求内容过大，请缩短消息或减少数据后重试。",
                }, headers={"X-Request-ID": request.state.request_id, "Cache-Control": "no-store"})
        limit_config = rate_limit_for(request)
        if limit_config is not None:
            category, limit = limit_config
            decision = rate_limiter.check(f"{client_key(request)}:{category}", limit=limit)
            if not decision.allowed:
                response = JSONResponse(status_code=429, content={
                    "request_id": request.state.request_id,
                    "code": "RATE_LIMITED",
                    "message": "请求过于频繁，请稍后重试。",
                    "retry_after_seconds": decision.retry_after_seconds,
                })
                response.headers["X-Request-ID"] = request.state.request_id
                response.headers["X-Content-Type-Options"] = "nosniff"
                response.headers["Cache-Control"] = "no-store"
                response.headers["Retry-After"] = str(decision.retry_after_seconds)
                response.headers["X-RateLimit-Limit"] = str(limit)
                response.headers["X-RateLimit-Remaining"] = "0"
                log_http_request(
                    request_id=request.state.request_id, method=request.method, path=request.url.path,
                    status_code=response.status_code, duration_ms=(monotonic() - request_started) * 1000,
                )
                return response
        try:
            response = await call_next(request)
        except Exception:
            log_http_request(
                request_id=request.state.request_id, method=request.method, path=request.url.path,
                status_code=500, duration_ms=(monotonic() - request_started) * 1000,
            )
            raise
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=()"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if limit_config is not None:
            response.headers["X-RateLimit-Limit"] = str(limit)
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        if request.url.path.startswith(("/share/", "/api/shares/")):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        if settings.app_env == "production":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
                "img-src 'self' data: blob: https:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self' https://webapi.amap.com; connect-src 'self' https://webapi.amap.com"
            )
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        log_http_request(
            request_id=request.state.request_id, method=request.method, path=request.url.path,
            status_code=response.status_code, duration_ms=(monotonic() - request_started) * 1000,
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        issues = []
        for error in exc.errors():
            field = ".".join(str(part) for part in error["loc"] if part != "body")
            issues.append({"field": field, "message": "请检查该项的格式、长度或取值范围"})
        return JSONResponse(status_code=422, content={
            "request_id": request.state.request_id,
            "code": "INVALID_INPUT", "message": "请检查旅行条件", "field_errors": issues,
        })

    @app.get("/api/health", tags=["System"])
    async def health(request: Request):
        return {
            "request_id": request.state.request_id,
            "status": "ok", "service": "city-travel-assistant", "version": VERSION,
            "environment": settings.app_env,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "uptime_seconds": round(monotonic() - started_at, 2),
            "capabilities": {
                "trip_validation": True,
                # A plan needs the model plus the server-side AMap Web Service
                # key.  Rendering the interactive browser map additionally needs
                # the JS key and security code.
                "itinerary_generation": settings.llm_configured and settings.amap_web_service_configured,
                "chat": settings.llm_configured,
                "maps": settings.amap_client_configured,
                "saved_trips": True,
                "minimax_tts": settings.minimax_tts_configured,
                "minimax_trip_visual": settings.minimax_image_configured,
            },
            "configuration": {
                "llm_configured": settings.llm_configured,
                "amap_web_service_configured": settings.amap_web_service_configured,
                "amap_client_configured": settings.amap_client_configured,
                "share_signing_configured": settings.share_signing_configured,
                "minimax_tts_configured": settings.minimax_tts_configured,
                "minimax_image_configured": settings.minimax_image_configured,
            },
        }

    @app.post("/api/auth/register", tags=["Authentication"], status_code=201)
    async def register_account(value: AuthRegisterRequest, request: Request):
        try:
            store.register_account(email=value.email, password=value.password)
            expires_at = (datetime.now(timezone.utc) + timedelta(hours=settings.auth_session_hours)).isoformat()
            session, token = store.create_session(email=value.email, password=value.password, expires_at=expires_at)
            response = JSONResponse(status_code=201, content={"request_id": request.state.request_id, "data": session.model_dump()})
            set_session(response, token)
            return response
        except StorageError as exc:
            status = 409 if exc.code == "AUTH_EMAIL_EXISTS" else 503
            return storage_error(request, exc, status=status)

    @app.post("/api/auth/login", tags=["Authentication"])
    async def login_account(value: AuthRegisterRequest, request: Request):
        try:
            expires_at = (datetime.now(timezone.utc) + timedelta(hours=settings.auth_session_hours)).isoformat()
            session, token = store.create_session(email=value.email, password=value.password, expires_at=expires_at)
            response = JSONResponse(content={"request_id": request.state.request_id, "data": session.model_dump()})
            set_session(response, token)
            return response
        except StorageError as exc:
            status = 401 if exc.code == "AUTH_INVALID_CREDENTIALS" else 503
            return storage_error(request, exc, status=status)

    @app.post("/api/auth/logout", tags=["Authentication"])
    async def logout_account(request: Request):
        token = request.cookies.get(SESSION_COOKIE, "")
        if token:
            try:
                store.revoke_session(token)
            except StorageError as exc:
                return storage_error(request, exc)
        response = JSONResponse(content={"request_id": request.state.request_id, "data": {"logged_out": True}})
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    @app.get("/api/auth/me", tags=["Authentication"])
    async def current_account(request: Request):
        token = request.cookies.get(SESSION_COOKIE, "")
        if not token:
            return JSONResponse(status_code=401, content={
                "request_id": request.state.request_id, "code": "AUTH_REQUIRED", "message": "尚未登录。",
            })
        try:
            resolved = store.session_user(token)
        except StorageError as exc:
            return storage_error(request, exc)
        if not resolved:
            return JSONResponse(status_code=401, content={
                "request_id": request.state.request_id, "code": "AUTH_REQUIRED", "message": "登录已失效，请重新登录。",
            })
        return {"request_id": request.state.request_id, "data": resolved[1].model_dump()}

    @app.get("/api/account/export", tags=["Authentication"])
    async def export_account_data(request: Request, user_id: str = Depends(storage_user)):
        try:
            data = await asyncio.to_thread(store.export_user_data, user_id=user_id)
            return JSONResponse(
                content={"request_id": request.state.request_id, "data": data},
                headers={"Content-Disposition": 'attachment; filename="city-travel-account-export.json"'},
            )
        except StorageError as exc:
            return storage_error(request, exc)

    @app.delete("/api/account", tags=["Authentication"])
    async def delete_account(request: Request, user_id: str = Depends(storage_user)):
        try:
            await asyncio.to_thread(store.delete_account, user_id=user_id)
            response = JSONResponse(content={"request_id": request.state.request_id, "data": {"deleted": True}})
            response.delete_cookie(SESSION_COOKIE, path="/")
            return response
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "ACCOUNT_NOT_FOUND" else 503)

    @app.post("/api/trips/validate", tags=["Trips"])
    async def check_trip(value: TripInput, request: Request):
        summary, issues = validate_trip(value)
        if issues:
            return JSONResponse(status_code=422, content={
                "request_id": request.state.request_id,
                "code": "INVALID_INPUT", "message": "请调整旅行条件",
                "field_errors": [issue.model_dump() for issue in issues],
            })
        return {"request_id": request.state.request_id, "data": summary}

    @app.post("/api/chat/stream", tags=["Chat"])
    async def chat_stream(value: ChatRequest, request: Request):
        """Relay model output as SSE without ever returning configuration secrets."""
        if not settings.llm_configured:
            return JSONResponse(status_code=503, content={
                "request_id": request.state.request_id,
                "code": "MODEL_NOT_CONFIGURED",
                "message": "模型服务未完成配置，请联系管理员设置服务端环境变量。",
            })

        try:
            client = model_client()
        except ModelClientError as exc:
            return JSONResponse(status_code=503, content={
                "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
            })
        if not chat_capacity.try_acquire():
            return capacity_error(request, code="CHAT_BUSY", message="当前对话请求较多，请稍后重试。")

        messages = [message.model_dump() for message in value.messages]

        async def relay() -> AsyncIterator[str]:
            try:
                async for delta in client.stream_chat(messages):
                    if await request.is_disconnected():
                        return
                    yield _sse("delta", {"delta": delta})
            except ModelClientError as exc:
                yield _sse("error", {"code": exc.code, "message": exc.message})
            except Exception:
                # Do not reflect arbitrary upstream exception text to the browser.
                yield _sse("error", {
                    "code": "MODEL_REQUEST_FAILED",
                    "message": "模型服务请求失败，请稍后重试。",
                })
            else:
                yield _sse("done", {"status": "complete"})
            finally:
                chat_capacity.release()

        return StreamingResponse(
            relay(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @app.post("/api/assistant/stream", tags=["Chat"])
    async def assistant_stream(value: AssistantChatRequest, request: Request):
        """Supervisor-routed agent stream with visible, safe tool handoffs."""
        if not chat_capacity.try_acquire():
            return capacity_error(request, code="CHAT_BUSY", message="当前对话请求较多，请稍后重试。")

        async def relay() -> AsyncIterator[str]:
            try:
                async for event, data in travel_supervisor.stream(value):
                    if await request.is_disconnected():
                        return
                    yield _sse(event, data)
            except ModelClientError as exc:
                yield _sse("error", {"code": exc.code, "message": exc.message})
            except AmapServiceError as exc:
                yield _sse("error", {"code": exc.code, "message": exc.message})
            except Exception:
                yield _sse("error", {
                    "code": "MODEL_REQUEST_FAILED",
                    "message": "模型服务请求失败，请稍后重试。",
                })
            finally:
                chat_capacity.release()

        return StreamingResponse(
            relay(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"},
        )

    @app.get("/api/agents/catalog", tags=["Agents"])
    async def agent_catalog(request: Request):
        """Expose only public roles and MCP capabilities for product transparency."""
        return {
            "request_id": request.state.request_id,
            "data": {
                "architecture": "supervisor-subgraph",
                "agents": TravelSupervisor.catalog(),
                "mcp_tools": [tool["name"] for tool in AmapToolService(amap_service).definitions()],
            },
        }

    @app.post("/api/multimodal/narration", tags=["Multimodal"])
    async def synthesize_narration(
        value: NarrationSynthesisRequest,
        request: Request,
        _: str = Depends(storage_user),
    ):
        """Return one user-requested MP3 without persisting their itinerary text."""
        if not settings.minimax_tts_configured:
            return JSONResponse(status_code=503, content={
                "request_id": request.state.request_id,
                "code": "MINIMAX_NOT_CONFIGURED",
                "message": "云端语音服务尚未完成配置，可使用本机播报。",
            })
        try:
            audio = await minimax_service.synthesize(value.text)
            return Response(
                content=audio,
                media_type="audio/mpeg",
                headers={"Cache-Control": "no-store", "Content-Disposition": "inline; filename=itinerary-narration.mp3"},
            )
        except MiniMaxServiceError as exc:
            status = 503 if exc.code in {"MINIMAX_NOT_CONFIGURED", "MINIMAX_CIRCUIT_OPEN"} else 502
            return JSONResponse(status_code=status, content={
                "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
            })

    @app.post("/api/multimodal/trip-cover", tags=["Multimodal"])
    async def generate_trip_cover(
        value: TripVisualRequest,
        request: Request,
        _: str = Depends(storage_user),
    ):
        """Generate a transient cover from bounded day fields, never a raw prompt."""
        if not settings.minimax_image_configured:
            return JSONResponse(status_code=503, content={
                "request_id": request.state.request_id,
                "code": "MINIMAX_NOT_CONFIGURED",
                "message": "景点视觉服务尚未完成配置。",
            })
        try:
            image = await minimax_service.generate_trip_cover(
                city=value.city, theme=value.theme, places=value.places,
            )
            return Response(
                content=image,
                media_type="image/jpeg",
                headers={"Cache-Control": "no-store", "Content-Disposition": "inline; filename=trip-cover.jpg"},
            )
        except MiniMaxServiceError as exc:
            status = 503 if exc.code in {"MINIMAX_NOT_CONFIGURED", "MINIMAX_CIRCUIT_OPEN"} else 502
            return JSONResponse(status_code=status, content={
                "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
            })

    @app.post("/api/itineraries/plan", tags=["Itineraries"])
    async def plan_itinerary(value: ItineraryPlanRequest, request: Request, user_id: str = Depends(storage_user)):
        """Run the LangGraph planner and return only structured, safe travel data."""
        if not plan_capacity.try_acquire():
            return capacity_error(request, code="PLANNER_BUSY", message="当前规划任务较多，请稍后重试。")
        try:
            value = await apply_place_feedback_to_request(value, user_id)
            planner = itinerary_planner_factory(settings) if itinerary_planner_factory else ItineraryPlanner(
                settings,
                amap_service=amap_service,
                model_client_factory=lambda _: model_client(),
            )
            data = await planner.plan(value)
            if value.persist and data.status == "complete" and data.itinerary is not None:
                data.trip_id = await asyncio.to_thread(store.save_plan, user_id=user_id, request=value, response=data)
            return {"request_id": request.state.request_id, "data": data.model_dump()}
        except ModelClientError as exc:
            status = 503 if exc.code == "MODEL_NOT_CONFIGURED" else 502
            return JSONResponse(status_code=status, content={
                "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
            })
        except AmapServiceError as exc:
            status = 503 if exc.code == "AMAP_NOT_CONFIGURED" else 502
            return JSONResponse(status_code=status, content={
                "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
            })
        except StorageError as exc:
            status = 404 if exc.code == "TRIP_NOT_FOUND" else 503
            return storage_error(request, exc, status=status)
        except Exception:
            return JSONResponse(status_code=502, content={
                "request_id": request.state.request_id,
                "code": "ITINERARY_REQUEST_FAILED",
                "message": "行程生成请求失败，请稍后重试。",
            })
        finally:
            plan_capacity.release()

    @app.post("/api/itineraries/plan/stream", tags=["Itineraries"])
    async def stream_plan_itinerary(value: ItineraryPlanRequest, request: Request, user_id: str = Depends(storage_user)):
        """SSE planning stream: real workflow stages, then safe character chunks."""
        if not plan_capacity.try_acquire():
            return capacity_error(request, code="PLANNER_BUSY", message="当前规划任务较多，请稍后重试。")

        async def relay() -> AsyncIterator[str]:
            progress_queue: asyncio.Queue[dict[str, str]] = asyncio.Queue()

            async def report(stage: str, text: str) -> None:
                await progress_queue.put({"stage": stage, "text": text})

            task: asyncio.Task | None = None
            try:
                planned_value = await apply_place_feedback_to_request(value, user_id)
                planner = itinerary_planner_factory(settings) if itinerary_planner_factory else ItineraryPlanner(
                    settings, amap_service=amap_service, model_client_factory=lambda _: model_client(),
                )
                task = asyncio.create_task(planner.plan(planned_value, progress=report))
                while not task.done() or not progress_queue.empty():
                    try:
                        progress = await asyncio.wait_for(progress_queue.get(), timeout=0.25)
                    except TimeoutError:
                        continue
                    if await request.is_disconnected():
                        task.cancel()
                        return
                    yield _sse("progress", progress)
                data = await task
                if planned_value.persist and data.status == "complete" and data.itinerary is not None:
                    data.trip_id = await asyncio.to_thread(store.save_plan, user_id=user_id, request=planned_value, response=data)
                # The structured planner has no free-form answer until tools
                # finish. Streaming the final safe sentence character by
                # character keeps the chat responsive without inventing facts.
                for character in data.assistant_message:
                    if await request.is_disconnected():
                        return
                    yield _sse("delta", {"delta": character})
                yield _sse("complete", {"data": data.model_dump(mode="json")})
            except ModelClientError as exc:
                yield _sse("error", {"code": exc.code, "message": exc.message})
            except AmapServiceError as exc:
                yield _sse("error", {"code": exc.code, "message": exc.message})
            except StorageError as exc:
                yield _sse("error", {"code": exc.code, "message": exc.message})
            except Exception:
                yield _sse("error", {
                    "code": "ITINERARY_REQUEST_FAILED", "message": "行程生成请求失败，请稍后重试。",
                })
            finally:
                if task is not None and not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
                plan_capacity.release()

        return StreamingResponse(relay(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.post("/api/trips/save", tags=["Saved trips"])
    async def save_draft(value: SavedDraftRequest, request: Request, user_id: str = Depends(storage_user)):
        try:
            trip_id = await asyncio.to_thread(
                store.save_draft, user_id=user_id, trip=value.trip, itinerary=value.itinerary,
                messages=value.messages, trip_id=value.trip_id,
            )
            return {"request_id": request.state.request_id, "data": {"trip_id": trip_id}}
        except StorageError as exc:
            status = 404 if exc.code == "TRIP_NOT_FOUND" else 503
            return storage_error(request, exc, status=status)

    @app.get("/api/preferences", tags=["Saved trips"])
    async def get_preferences(request: Request, user_id: str = Depends(storage_user)):
        try:
            data = await asyncio.to_thread(store.get_preferences, user_id)
            return {"request_id": request.state.request_id, "data": data.model_dump()}
        except StorageError as exc:
            return storage_error(request, exc)

    @app.put("/api/preferences", tags=["Saved trips"])
    async def update_preferences(value: UserPreferencesUpdate, request: Request, user_id: str = Depends(storage_user)):
        try:
            data = await asyncio.to_thread(store.update_preferences, user_id=user_id, changes=value)
            return {"request_id": request.state.request_id, "data": data.model_dump()}
        except StorageError as exc:
            return storage_error(request, exc)

    @app.get("/api/preferences/place-feedback", tags=["Saved trips"])
    async def list_place_feedback(city: CityName, request: Request, user_id: str = Depends(storage_user)):
        try:
            data = await asyncio.to_thread(store.list_place_feedback, user_id=user_id, city=city.strip())
            return {"request_id": request.state.request_id, "data": {"feedback": [item.model_dump() for item in data]}}
        except StorageError as exc:
            return storage_error(request, exc)

    @app.post("/api/preferences/place-feedback", tags=["Saved trips"])
    async def save_place_feedback(value: PlaceFeedbackInput, request: Request, user_id: str = Depends(storage_user)):
        try:
            data = await asyncio.to_thread(store.save_place_feedback, user_id=user_id, value=value)
            return {"request_id": request.state.request_id, "data": data.model_dump()}
        except StorageError as exc:
            return storage_error(request, exc)

    @app.get("/api/trips", tags=["Saved trips"])
    async def list_saved_trips(request: Request, user_id: str = Depends(storage_user)):
        try:
            data = await asyncio.to_thread(store.list_trips, user_id)
            return {"request_id": request.state.request_id, "data": {"trips": [item.model_dump() for item in data]}}
        except StorageError as exc:
            return storage_error(request, exc)

    @app.get("/api/trips/{trip_id}", tags=["Saved trips"])
    async def get_saved_trip(trip_id: StoredTripId, request: Request, user_id: str = Depends(storage_user)):
        try:
            data = await asyncio.to_thread(store.get_trip, user_id=user_id, trip_id=trip_id)
            return {"request_id": request.state.request_id, "data": data.model_dump(mode="json")}
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "TRIP_NOT_FOUND" else 503)

    @app.patch("/api/trips/{trip_id}", tags=["Saved trips"])
    async def rename_saved_trip(
        trip_id: StoredTripId,
        value: TripTitleUpdate,
        request: Request,
        user_id: str = Depends(storage_user),
    ):
        try:
            data = await asyncio.to_thread(store.rename_trip, user_id=user_id, trip_id=trip_id, title=value.title)
            return {"request_id": request.state.request_id, "data": data.model_dump()}
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "TRIP_NOT_FOUND" else 503)

    @app.delete("/api/trips/{trip_id}", tags=["Saved trips"])
    async def delete_saved_trip(trip_id: StoredTripId, request: Request, user_id: str = Depends(storage_user)):
        try:
            await asyncio.to_thread(store.delete_trip, user_id=user_id, trip_id=trip_id)
            return {"request_id": request.state.request_id, "data": {"id": trip_id, "deleted": True}}
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "TRIP_NOT_FOUND" else 503)

    def itinerary_download(title, itinerary, *, version_label: str, filename_base: str, export_format: ExportFormat) -> Response:
        if export_format == "txt":
            return Response(
                content="\ufeff" + render_itinerary_text(title, itinerary, version_label=version_label),
                media_type="text/plain; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{filename_base}.txt"'},
            )
        if export_format == "ics":
            return Response(
                content=render_itinerary_ical(title, itinerary), media_type="text/calendar; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{filename_base}.ics"'},
            )
        if export_format == "geojson":
            return Response(
                content=render_itinerary_geojson(title, itinerary), media_type="application/geo+json",
                headers={"Content-Disposition": f'attachment; filename="{filename_base}.geojson"'},
            )
        return Response(
            content=render_itinerary_pdf(title, itinerary, version_label=version_label), media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename_base}.pdf"'},
        )

    @app.get("/api/trips/{trip_id}/export", tags=["Sharing"])
    async def export_saved_trip(
        trip_id: StoredTripId,
        request: Request,
        export_format: ExportFormat = "txt",
        user_id: str = Depends(storage_user),
    ):
        try:
            saved = await asyncio.to_thread(store.get_trip, user_id=user_id, trip_id=trip_id)
            return await asyncio.to_thread(
                itinerary_download, saved.title, public_itinerary(saved.itinerary),
                version_label=f"已保存版本更新时间：{saved.updated_at}", filename_base=f"itinerary-{trip_id}", export_format=export_format,
            )
        except ExportRenderError as exc:
            return JSONResponse(status_code=503, content={
                "request_id": request.state.request_id, "code": "EXPORT_UNAVAILABLE", "message": str(exc),
            })
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "TRIP_NOT_FOUND" else 503)

    @app.post("/api/trips/{trip_id}/shares", tags=["Sharing"], status_code=201)
    async def create_trip_share(trip_id: StoredTripId, request: Request, user_id: str = Depends(storage_user)):
        try:
            data = await asyncio.to_thread(
                store.create_share, user_id=user_id, trip_id=trip_id, idempotency_key=idempotency_key(request),
            )
            return {"request_id": request.state.request_id, "data": data.model_dump()}
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "TRIP_NOT_FOUND" else 503)

    @app.get("/api/trips/{trip_id}/shares", tags=["Sharing"])
    async def list_trip_shares(trip_id: StoredTripId, request: Request, user_id: str = Depends(storage_user)):
        try:
            data = await asyncio.to_thread(store.list_shares, user_id=user_id, trip_id=trip_id)
            return {"request_id": request.state.request_id, "data": {"shares": [item.model_dump() for item in data]}}
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "TRIP_NOT_FOUND" else 503)

    @app.delete("/api/trips/{trip_id}/shares/{token}", tags=["Sharing"])
    async def revoke_trip_share(trip_id: StoredTripId, token: ShareToken, request: Request, user_id: str = Depends(storage_user)):
        try:
            await asyncio.to_thread(store.revoke_share, user_id=user_id, trip_id=trip_id, token=token)
            return {"request_id": request.state.request_id, "data": {"revoked": True}}
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "SHARE_NOT_FOUND" else 503)

    @app.get("/api/shares/{token}", tags=["Sharing"])
    async def get_shared_trip(token: ShareToken, request: Request):
        try:
            data = await asyncio.to_thread(store.get_share, token)
            return {"request_id": request.state.request_id, "data": data.model_dump()}
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "SHARE_NOT_FOUND" else 503)

    @app.get("/api/shares/{token}/export", tags=["Sharing"])
    async def export_shared_trip(token: ShareToken, request: Request, export_format: ExportFormat = "txt"):
        try:
            data = await asyncio.to_thread(store.get_share, token)
            return await asyncio.to_thread(
                itinerary_download, data.title, data.itinerary,
                version_label=f"分享快照创建时间：{data.created_at}；后续修改原行程不会更新本快照。",
                filename_base="shared-itinerary", export_format=export_format,
            )
        except ExportRenderError as exc:
            return JSONResponse(status_code=503, content={
                "request_id": request.state.request_id, "code": "EXPORT_UNAVAILABLE", "message": str(exc),
            })
        except StorageError as exc:
            return storage_error(request, exc, status=404 if exc.code == "SHARE_NOT_FOUND" else 503)

    def map_configuration_error(request: Request) -> JSONResponse | None:
        if settings.amap_web_service_configured:
            return None
        return JSONResponse(status_code=503, content={
            "request_id": request.state.request_id,
            "code": "AMAP_NOT_CONFIGURED",
            "message": "地图服务未完成配置，请联系管理员设置服务端环境变量。",
        })

    @app.get("/api/maps/client-config", tags=["Maps"])
    async def map_client_config(request: Request):
        # AMap's browser SDK requires its browser-restricted JS credentials.
        # The Web Service key is deliberately never returned from this endpoint.
        return {
            "request_id": request.state.request_id,
            "enabled": settings.amap_client_configured,
            "js_api_key": settings.amap_js_key if settings.amap_client_configured else "",
            "security_js_code": settings.amap_security_code.get_secret_value() if settings.amap_client_configured else "",
        }

    @app.post("/api/maps/geocode", tags=["Maps"])
    async def geocode_city(value: CityGeocodeRequest, request: Request):
        if error := map_configuration_error(request):
            return error
        try:
            data = await amap_service.geocode_city(value.city)
            return {"request_id": request.state.request_id, "data": data}
        except AmapServiceError as exc:
            return JSONResponse(status_code=502, content={
                "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
            })

    @app.post("/api/maps/places/search", tags=["Maps"])
    async def search_places(value: PlaceSearchRequest, request: Request):
        if error := map_configuration_error(request):
            return error
        try:
            data = await amap_service.search_places(
                city=value.city, keywords=value.keywords, page=value.page,
            )
            return {"request_id": request.state.request_id, "data": data}
        except AmapServiceError as exc:
            return JSONResponse(status_code=502, content={
                "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
            })

    @app.post("/api/maps/route", tags=["Maps"])
    async def plan_route(value: RouteRequest, request: Request):
        if error := map_configuration_error(request):
            return error
        try:
            data = await amap_service.plan_route(
                origin=value.origin.model_dump(),
                destination=value.destination.model_dump(),
                strategy=value.strategy,
                travel_mode=value.travel_mode,
                city=value.city,
            )
            return {"request_id": request.state.request_id, "data": data}
        except AmapServiceError as exc:
            return JSONResponse(status_code=502, content={
                "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
            })

    @app.post("/api/weather", tags=["Weather"])
    async def get_weather(value: WeatherRequest, request: Request):
        """Read only the weather for selected trip dates; no key reaches the browser."""
        if error := map_configuration_error(request):
            return error
        try:
            data = await amap_service.get_weather(
                city=value.city, start_date=value.start_date, end_date=value.end_date,
            )
            return {"request_id": request.state.request_id, "data": data}
        except AmapServiceError as exc:
            return JSONResponse(status_code=502, content={
                "request_id": request.state.request_id, "code": exc.code, "message": exc.message,
            })

    # API mistakes must remain JSON 404s, including when a built SPA is served.
    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def unknown_api(path: str):
        return JSONResponse(status_code=404, content={"code": "NOT_FOUND", "message": "接口不存在"})

    frontend = static_dir or PROJECT_ROOT / "dist"
    if (frontend / "index.html").is_file():
        if (frontend / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")
        if (frontend / "images").is_dir():
            app.mount("/images", StaticFiles(directory=frontend / "images"), name="images")

        @app.get("/", include_in_schema=False)
        async def homepage():
            return FileResponse(frontend / "index.html", headers={"Cache-Control": "no-cache"})

        @app.get("/share/{token}", include_in_schema=False)
        async def shared_page(token: str):
            return FileResponse(frontend / "index.html")
    else:
        @app.get("/", include_in_schema=False)
        async def development_root():
            return {"service": settings.app_name, "homepage": "http://localhost:5173",
                    "health": "/api/health", "docs": "/docs"}

    return app


app = create_app()

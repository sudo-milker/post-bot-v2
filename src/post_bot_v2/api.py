import asyncio
import hmac
import json
import logging
import os
import re
import shutil
import sqlite3
import time
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from post_bot_v2 import __version__
from post_bot_v2.automation import Engine, Scheduler
from post_bot_v2.config import Config
from post_bot_v2.db import migrate, schema_ready
from post_bot_v2.facebook import FacebookVerifier
from post_bot_v2.models import Content, EnabledChange, ImportBundle, Resolution, StateChange, normalized
from post_bot_v2.publisher import FacebookPublisher
from post_bot_v2.schedule import Schedule
from post_bot_v2.store import Problem, Store

logger = logging.getLogger("post_bot_v2")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.propagate = False


def event(name, **values):
    logger.info(json.dumps({"event": name, **values}, separators=(",", ":")))


class Boundary:
    """Authenticate before reading bodies; cap streamed bodies; never log user data or raw paths."""
    def __init__(self, app, config, api_key):
        self.app, self.config, self.api_key = app, config, api_key
        self.heavy = asyncio.Semaphore(1)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id, start = str(uuid4()), time.monotonic()
        headers = scope.get("headers", [])
        auths = [v for k, v in headers if k.lower() == b"authorization"]
        method = scope["method"]
        # The only anonymous route contains no operational or account information.
        anonymous = scope["path"] == "/healthz" and method in {"GET", "HEAD"}
        reject_headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                          "X-Request-ID": request_id}
        if not anonymous and (len(auths) != 1 or
                              not hmac.compare_digest(auths[0], b"Bearer " + self.api_key.encode())):
            response = JSONResponse({"error": "unauthorized"}, 401,
                                    headers={**reject_headers, "WWW-Authenticate": "Bearer"})
            event("authentication_rejected", request_id=request_id)
            return await response(scope, receive, send)
        if any(k.lower() == b"origin" for k, v in headers):
            return await JSONResponse({"error": "browser_origin_not_allowed"}, 403,
                                      headers=reject_headers)(scope, receive, send)
        scope["request_id"] = request_id
        status, started = 500, False

        async def safe_send(message):
            nonlocal status, started
            if message["type"] == "http.response.start":
                status, started = message["status"], True
                message["headers"] += [(b"x-request-id", request_id.encode()),
                                       (b"cache-control", b"no-store"),
                                       (b"x-content-type-options", b"nosniff")]
            await send(message)

        # Buffer at most the configured cap before JSON/image parsing; includes chunked requests.
        parts, size = [], 0
        limited = method in {"POST", "PUT", "DELETE"} or scope["path"] == "/v1/library/export"
        if limited:
            await self.heavy.acquire()
        try:
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body = message.get("body", b"")
                size += len(body)
                if size > self.config.max_body_bytes:
                    return await JSONResponse({"error": "request_too_large"}, 413)(scope, receive, safe_send)
                parts.append(body)
                if not message.get("more_body", False):
                    break
            consumed = False

            async def replay():
                nonlocal consumed
                if not consumed:
                    consumed = True
                    return {"type": "http.request", "body": b"".join(parts), "more_body": False}
                return await receive()

            await self.app(scope, replay, safe_send)
        except Exception:
            # A fixed event is safer than exception repr/traceback (which can contain requests/secrets).
            event("request_failed", request_id=request_id)
            if not started:
                await JSONResponse({"error": "internal_error"}, 500)(scope, receive, safe_send)
        finally:
            if limited:
                self.heavy.release()
            route = scope.get("route")
            event("request", request_id=request_id, method=method if method in
                  {"GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS"} else "OTHER",
                  route=getattr(route, "path", "unmatched"), status=status,
                  duration_ms=round((time.monotonic()-start)*1000))


def revision(if_match: Annotated[str | None, Header()] = None):
    if if_match is None:
        raise Problem("if_match_required", 428)
    if not re.fullmatch(r'(?:[1-9][0-9]{0,9}|"[1-9][0-9]{0,9}")', if_match):
        raise Problem("invalid_if_match", 400)
    return int(if_match.strip('"'))


def create_app(config=None, facebook_transport=None):
    config = config or Config.from_env()
    config.validate()
    key = config.api_key()
    store, facebook = Store(config), FacebookVerifier(config, facebook_transport)
    engine = Engine(config, FacebookPublisher(config, facebook_transport))
    scheduler = Scheduler(engine)

    @asynccontextmanager
    async def lifespan(app):
        os.umask(0o077)
        config.data_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        config.media_root.mkdir(exist_ok=True, mode=0o700)
        migrate(config.database)
        event("startup", version=__version__, publishing_enabled=config.live_enabled)
        if config.environment != 'test':
            scheduler.start()
        try:
            yield
        finally:
            await asyncio.to_thread(scheduler.stop)
        # Connections are scoped to requests; graceful Uvicorn shutdown drains requests first.
        event("shutdown")

    app = FastAPI(title="Post Bot V2 private API", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.add_middleware(Boundary, config=config, api_key=key)
    app.state.store, app.state.config = store, config
    app.state.engine, app.state.scheduler = engine, scheduler

    def openapi():
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=__version__, routes=app.routes)
            schema.setdefault("components", {}).setdefault("securitySchemes", {})["ServiceBearer"] = {
                "type": "http", "scheme": "bearer",
                "description": "Server-held API key; never pass this credential to a browser."}
            schema["security"] = [{"ServiceBearer": []}]
            schema["paths"]["/healthz"]["get"]["security"] = []
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi

    @app.exception_handler(Problem)
    async def problem(request, exc):
        return JSONResponse({"error": exc.code}, exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"error": "invalid_request"}, 422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        codes = {404: "not_found", 405: "method_not_allowed", 400: "bad_request"}
        return JSONResponse({"error": codes.get(exc.status_code, "request_rejected")}, exc.status_code)

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity(request, exc):
        return JSONResponse({"error": "content_conflict"}, 409)

    @app.exception_handler(sqlite3.OperationalError)
    async def database_error(request, exc):
        return JSONResponse({"error": "storage_temporarily_unavailable"}, 503)

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz")
    def ready():
        ready = schema_ready(config.database.resolve())
        if config.environment == 'production':
            ready = ready and scheduler.owned and scheduler.last_error is None
        try:
            probe = config.data_root / (".ready-" + str(uuid4()))
            with probe.open("xb") as f:
                f.write(b"ok")
            probe.unlink()
            media_probe = config.media_root / (".ready-" + str(uuid4()))
            with media_probe.open("xb") as f:
                f.write(b"ok")
            media_probe.unlink()
            ready = ready and shutil.disk_usage(config.data_root).free > 32 * 1024 * 1024
        except OSError:
            ready = False
        return JSONResponse({"status": "ready" if ready else "not_ready", "version": __version__,
                             "publishing_enabled": config.live_enabled,
                             "scheduling_enabled": engine.settings()['enabled']}, 200 if ready else 503)

    router = APIRouter(prefix="/v1")

    @router.get("/openapi.json")
    def schema():
        return app.openapi()

    @router.get("/posts")
    def posts(state: str | None = Query(None, pattern="^(draft|approved|archived)$"),
              category: str | None = Query(None, max_length=64),
              tag: str | None = Query(None, max_length=64), limit: int = Query(50, ge=1, le=100),
              offset: int = Query(0, ge=0), q: str | None = Query(None, max_length=200),
              enabled: bool | None = None):
        return store.list(state, normalized(category) if category else None,
                          normalized(tag) if tag else None, limit, offset, q.strip() if q else None, enabled)

    @router.get('/overview')
    def overview():
        return {**store.overview(), 'facebook': facebook.status(),
                'storage_ready': schema_ready(config.database.resolve()), 'backend_healthy': True,
                'publishing_enabled': config.live_enabled, 'scheduling_enabled': engine.settings()['enabled']}

    @router.post("/posts", status_code=201)
    def create(content: Content):
        return store.create(content)

    @router.get("/posts/{post_id}")
    def get(post_id: UUID, response: Response):
        post = store.get(str(post_id))
        response.headers["ETag"] = f'"{post["revision"]}"'
        return post

    @router.put("/posts/{post_id}")
    def update(post_id: UUID, content: Content, if_match: Annotated[str | None, Header()] = None):
        return store.update(str(post_id), content, revision(if_match))

    @router.put("/posts/{post_id}/state")
    def state(post_id: UUID, change: StateChange, if_match: Annotated[str | None, Header()] = None):
        return store.set_state(str(post_id), change.state, revision(if_match))

    @router.put('/posts/{post_id}/enabled')
    def enabled(post_id: UUID, change: EnabledChange, if_match: Annotated[str | None, Header()] = None):
        return store.set_enabled(str(post_id), change.enabled, revision(if_match))

    @router.get('/automation')
    def automation():
        return {**engine.status(), 'scheduler_running': scheduler.owned,
                'scheduler_error': scheduler.last_error}

    @router.put('/automation')
    def configure(change: Schedule, if_match: Annotated[str | None, Header()] = None):
        return engine.configure(change, revision(if_match))

    @router.get('/publications')
    def publications(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
        return engine.history(limit, offset)

    @router.post('/publications/{attempt_id}/resolution')
    def resolve(attempt_id: UUID, change: Resolution):
        return engine.resolve(str(attempt_id), change.outcome, change.note, change.facebook_id)

    @router.post('/posts/{post_id}/publish')
    def publish(post_id: UUID, idempotency_key: Annotated[str | None, Header()] = None):
        if not idempotency_key:
            raise Problem('idempotency_key_required', 428)
        try:
            request_id = str(UUID(idempotency_key))
        except ValueError:
            raise Problem('invalid_idempotency_key', 400) from None
        attempt = engine.claim(post_id=str(post_id), request_id=request_id)
        if attempt:
            engine.dispatch(attempt)
        return engine.manual_result(request_id)

    @router.delete("/posts/{post_id}")
    def archive(post_id: UUID, if_match: Annotated[str | None, Header()] = None):
        return store.set_state(str(post_id), "archived", revision(if_match))

    @router.post("/posts/{post_id}/approval")
    def approve(post_id: UUID, if_match: Annotated[str | None, Header()] = None):
        return store.approve(str(post_id), revision(if_match))

    @router.put("/posts/{post_id}/image")
    async def upload(post_id: UUID, request: Request, if_match: Annotated[str | None, Header()] = None):
        if request.headers.get("content-type", "").split(";")[0] not in {
                "image/jpeg", "image/png", "image/webp", "application/octet-stream"}:
            raise Problem("unsupported_media_type", 415)
        # Avoid running image decoding on the async event loop.
        from starlette.concurrency import run_in_threadpool
        data = await request.body()
        return await run_in_threadpool(store.upload, str(post_id), data, revision(if_match))

    @router.get("/posts/{post_id}/image/{kind}")
    def image(post_id: UUID, kind: str, revision: int | None = Query(None, ge=1)):
        if kind not in {"original", "rendition", "thumbnail"}:
            raise Problem("image_variant_not_found", 404)
        data, mime = store.image_bytes(str(post_id), kind, revision)
        return Response(data, media_type=mime)

    @router.get("/posts/{post_id}/preview")
    def preview(post_id: UUID, variation: int = Query(0, ge=0, le=10)):
        return store.preview(str(post_id), variation)

    @router.get("/library/export")
    def export(limit: int = Query(20, ge=1, le=20), offset: int = Query(0, ge=0)):
        return store.export(limit, offset)

    @router.post("/library/import")
    def import_posts(bundle: ImportBundle):
        return store.import_bundle(bundle)

    @router.get("/facebook/connection")
    def connection():
        return facebook.status()

    @router.post("/facebook/connection/check")
    def check():
        return facebook.check()

    app.include_router(router)
    return app

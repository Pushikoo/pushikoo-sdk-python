import asyncio
import inspect
import logging
import re
import time
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from . import logs
from .context import CallContext
from .errors import PluginError
from .host import Host, Settings
from .migration import validate_config
from .models import (
    Call,
    Dropped,
    Error,
    Fetched,
    FetchRequest,
    FetchResponse,
    Health,
    Ids,
    ListRequest,
    MessageRequest,
    MigrateConfigRequest,
    MigrateConfigResponse,
    Processed,
    Pushed,
)
from .plugin import Getter, Plugin, Processer, Pusher
from .watchdog import Draining, Watchdog

logger = logging.getLogger(__name__)


def failure(status: int, code: str, message: str, retryable=False):
    return JSONResponse(
        Error(code=code, message=message, retryable=retryable).model_dump(
            exclude_none=True
        ),
        status,
    )


def draining():
    return failure(503, "draining", "Plugin restarting", True)


async def _call(method, *args):
    if inspect.iscoroutinefunction(method):
        return await method(*args)
    result = await run_in_threadpool(method, *args)
    return await result if inspect.isawaitable(result) else result


def validate_partition(ids: list[str], results: FetchResponse):
    pending = set(ids)
    for item in results.results:
        if isinstance(item, Fetched):
            if item.message.source_id != item.id or item.id not in item.covers:
                raise ValueError("Invalid primary ID")
            covered = item.covers
        else:
            covered = [item.id]
        for key in covered:
            pending.remove(key)
    if pending:
        raise ValueError("Incomplete results")


def build_app(
    plugin: Plugin, *, settings: Settings | None = None, transport=None, watchdog=None
) -> FastAPI:
    manifest = plugin.manifest()

    @asynccontextmanager
    async def lifespan(app):
        cfg = settings or Settings.from_env()
        async with httpx.AsyncClient(
            base_url=cfg.url,
            trust_env=False,
            follow_redirects=False,
            timeout=10,
            transport=transport,
        ) as client:
            with watchdog or Watchdog() as guard:
                host = Host(cfg, manifest, client, guard)
                app.state.host = host
                app.state.data_root = cfg.root
                task = asyncio.create_task(host.run())
                try:
                    yield
                finally:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task

    app = FastAPI(lifespan=lifespan, openapi_url=None, redirect_slashes=False)

    @app.middleware("http")
    async def access(request: Request, call_next):
        path = request.url.path
        started = time.monotonic()
        token = logs.current.set({})
        try:
            response = await gate(request, call_next)
            if path != "/health" or response.status_code >= 400:
                logger.info(
                    "%s %s %d %.1fms",
                    request.method,
                    path,
                    response.status_code,
                    (time.monotonic() - started) * 1000,
                )
            return response
        finally:
            logs.current.reset(token)

    async def gate(request: Request, call_next):
        host = app.state.host
        if not host.authorized(request.headers.get("authorization", "")):
            return failure(401, "unauthorized", "Session required")
        if host.watchdog.draining:
            return draining()
        prefix = request.headers.get("x-forwarded-prefix", "").rstrip("/")
        if prefix and request.scope["path"].startswith("/ui/"):
            if not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)+", prefix) or any(
                p in (".", "..") for p in prefix.split("/")
            ):
                return failure(400, "invalid_prefix", "Invalid forwarded prefix")
            # Starlette routes on path minus root_path, and builds URLs from root_path.
            prefix = prefix.removesuffix("/ui")
            request.scope["root_path"] = prefix
            request.scope["path"] = prefix + request.scope["path"]
        try:
            return await call_next(request)
        except Exception as exc:
            # Not exc_info: a plugin with its own formatter would print the message.
            logger.error(
                "Unhandled plugin exception: %s",
                type(exc).__name__,
                extra={"locations": logs.exception_summary(exc)},
            )
            return failure(500, "internal_error", "Plugin execution failed")

    @app.exception_handler(Draining)
    async def stopping(request, exc):
        return draining()

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        # Only the watchdog signals drain. A raw HTTP status never opts into retries.
        status = 502 if exc.status_code == 503 else exc.status_code
        return failure(status, "http_error", "HTTP request failed")

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return failure(422, "invalid_request", "Invalid request")

    @app.exception_handler(PluginError)
    async def business_error(request, exc):
        return JSONResponse(
            exc.error.model_dump(exclude_none=True), 502 if exc.error.retryable else 400
        )

    async def invoke(payload, operation, method, *args):
        raw = payload.context
        if (record := logs.current.get()) is not None:
            record["call_id"] = raw.call_id
        host = app.state.host
        if raw.deadline <= datetime.now(UTC):
            raise PluginError("deadline_exceeded", "Call deadline already passed")
        if not host.session:
            raise PluginError("unregistered", "Host unavailable", retryable=True)
        call = Call(
            call_id=raw.call_id,
            instance_id=raw.instance_id,
            operation=operation,
            deadline=raw.deadline,
        )
        with host.watchdog.track(call):
            try:
                ctx = CallContext(
                    raw,
                    plugin.config_model.model_validate(raw.config),
                    plugin.instance_config_model.model_validate(raw.instance_config),
                    host.session.host,
                    host,
                )
            except ValidationError:
                raise PluginError(
                    "invalid_config", "Configuration validation failed"
                ) from None
            return await _call(method, ctx, *args)

    @app.get("/manifest")
    async def describe():
        return manifest

    @app.get("/health")
    async def health():
        return Health()

    @app.post("/config/migrate")
    async def migrate(payload: MigrateConfigRequest) -> MigrateConfigResponse:
        if payload.from_version > manifest.config_version:
            raise PluginError(
                "invalid_config_version", "Cannot migrate from a newer version"
            )
        if payload.scope == "plugin":
            model, schema = plugin.config_model, manifest.config_schema
        else:
            model, schema = (
                plugin.instance_config_model,
                manifest.instance_config_schema,
            )
        try:
            config = await _call(
                plugin.migrate_config,
                payload.scope,
                payload.from_version,
                payload.config,
            )
        except ValueError:
            raise PluginError(
                "invalid_config", "Configuration migration failed"
            ) from None
        result = await run_in_threadpool(validate_config, model, schema, config)
        return MigrateConfigResponse(config=result)

    if plugin.ui is not None:
        app.include_router(plugin.ui, prefix="/ui")
    if isinstance(plugin, Getter):

        @app.post("/getter/list")
        async def timeline(payload: ListRequest):
            return TypeAdapter(Ids).validate_python(
                await invoke(payload, "/getter/list", plugin.list)
            )

        @app.post("/getter/fetch")
        async def fetch(payload: FetchRequest):
            results = await invoke(
                payload, "/getter/fetch", plugin.fetch, payload.ids.copy()
            )
            response = FetchResponse(results=results)
            validate_partition(payload.ids, response)
            return response
    elif isinstance(plugin, Processer):

        @app.post("/processer/process")
        async def process(payload: MessageRequest):
            result = await invoke(
                payload, "/processer/process", plugin.process, payload.message
            )
            if isinstance(result, Dropped):
                return result.model_dump(exclude_none=True)
            return Processed(message=result)
    elif isinstance(plugin, Pusher):

        @app.post("/pusher/push")
        async def push(payload: MessageRequest):
            result = await invoke(payload, "/pusher/push", plugin.push, payload.message)
            if result is not None:
                raise TypeError("push must return None")
            return Pushed()

    return app

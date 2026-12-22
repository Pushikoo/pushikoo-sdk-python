"""An in-process HTTP host and authenticated client for plugin tests."""

import asyncio
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
from fastapi import FastAPI, Form, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from .host import Settings
from .models import Heartbeat, Incompatible, Message, Registration
from .protocol import PROTOCOL_VERSION, compatible
from .server import build_app


class FakeHost:
    def __init__(
        self,
        *,
        protocol_version: str = PROTOCOL_VERSION,
    ):
        self.protocol_version = protocol_version
        self.boot_id = str(uuid4())
        self.token = None
        self.registrations = []
        self.calls = []
        self.files = {}
        self.secret = secrets.token_urlsafe()
        self.app = app = FastAPI()

        @app.middleware("http")
        async def auth(request: Request, call_next):
            if request.url.path != "/host/register" and (
                not self.token
                or request.headers.get("authorization") != "Bearer " + self.token
            ):
                return Response(status_code=401)
            return await call_next(request)

        @app.post("/host/register")
        async def register(payload: Registration):
            if payload.join_secret != self.secret:
                return Response(status_code=401)
            if not compatible(payload.protocol_version, local=self.protocol_version):
                error = Incompatible(
                    message="Protocol mismatch", protocol_version=self.protocol_version
                )
                return JSONResponse(
                    error.model_dump(exclude_none=True), status_code=409
                )
            self.registrations.append(payload)
            self.token = secrets.token_urlsafe()
            return {
                "session_token": self.token,
                "host": {
                    "host_version": "test",
                    "protocol_version": self.protocol_version,
                    "host_boot_id": self.boot_id,
                    "markdown": "pushikoo-md-1",
                    "max_upload_bytes": 52428800,
                    "public_url_enabled": False,
                    "ui_proxy_enabled": True,
                },
            }

        @app.post("/host/heartbeat")
        async def heartbeat(payload: Heartbeat):
            self.calls = payload.calls
            return {"host_boot_id": self.boot_id}

        @app.post("/host/files", status_code=201)
        async def upload(file: UploadFile, call_id: str = Form()):
            key = self.add_file(await file.read(), file.content_type, call_id)
            return {"id": key, "uri": "pushikoo://files/" + key}

        @app.get("/host/files/{key}")
        async def download(key: str):
            if key not in self.files:
                return Response(status_code=404)
            data, mime, _ = self.files[key]
            return Response(data, media_type=mime)

    def add_file(self, data: bytes, mime: str = "text/plain", call_id=None) -> str:
        key = str(uuid4())
        self.files[key] = (data, mime, call_id)
        return key

    def info(self, key: str):
        data, mime, _ = self.files[key]
        return {
            "size": len(data),
            "mime": mime,
            "sha256": sha256(data).hexdigest(),
            "internal_url": f"http://host/host/files/{key}",
        }


class PluginClient:
    def __init__(self, app, host, client):
        self.app = app
        self.host = host
        self.client = client

    async def migrate_config(
        self, scope: str, from_version: int, config: dict
    ) -> httpx.Response:
        return await self.client.post(
            "/config/migrate",
            json={"scope": scope, "from_version": from_version, "config": config},
            headers={"Authorization": "Bearer " + self.host.token},
        )

    async def call(self, path: str, *, context=None, **payload) -> httpx.Response:
        raw = {
            "call_id": str(uuid4()),
            "instance_id": "example",
            "deadline": (datetime.now(UTC) + timedelta(seconds=60)).isoformat(),
            "proxy": None,
            "public_ui_url": None,
            "timezone": "UTC",
            "config": {},
            "instance_config": {},
            "files": {},
        }
        raw.update(context or {})
        if isinstance(payload.get("message"), Message):
            payload["message"] = payload["message"].model_dump(mode="json")
        return await self.client.post(
            path,
            json={"context": raw, **payload},
            headers={"Authorization": "Bearer " + self.host.token},
        )


@asynccontextmanager
async def plugin_client(plugin, *, host=None, watchdog=None):
    """Start both ASGI apps without sockets or production environment variables."""
    host = host or FakeHost()
    with TemporaryDirectory() as tmp:
        cfg = Settings("http://host", "http://plugin", host.secret, Path(tmp))
        app = build_app(
            plugin,
            settings=cfg,
            transport=httpx.ASGITransport(app=host.app),
            watchdog=watchdog,
        )
        async with app.router.lifespan_context(app):
            await asyncio.wait_for(app.state.host.ready.wait(), 3)
            async with httpx.AsyncClient(
                base_url=cfg.plugin_url,
                transport=httpx.ASGITransport(app=app),
                headers={"Authorization": "Bearer " + host.token},
            ) as client:
                yield PluginClient(app, host, client)

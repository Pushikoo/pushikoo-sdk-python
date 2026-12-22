import asyncio
import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import httpx
from pydantic import TypeAdapter

from .errors import PluginError
from .models import (
    Heartbeat,
    HeartbeatResponse,
    HttpUrl,
    Manifest,
    Registered,
    Registration,
)
from .protocol import PROTOCOL_VERSION, compatible
from .watchdog import Watchdog

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    url: str
    plugin_url: str
    secret: str = field(repr=False)
    root: Path = Path("/data")

    @classmethod
    def from_env(cls):
        return cls(
            os.environ["PUSHIKOO_URL"],
            os.environ["PUSHIKOO_PLUGIN_URL"],
            os.environ["PUSHIKOO_JOIN_SECRET"],
            Path(os.getenv("PUSHIKOO_DATA_DIR", "/data")),
        )

    def __post_init__(self):
        check = TypeAdapter(HttpUrl)
        check.validate_python(self.url)
        check.validate_python(self.plugin_url)
        if not self.secret:
            raise ValueError("Empty join secret")


class Host:
    """One owner for registration, heartbeat and token rotation per lifespan."""

    def __init__(
        self,
        settings: Settings,
        manifest: Manifest,
        client: httpx.AsyncClient,
        watchdog: Watchdog,
    ):
        self.settings = settings
        self.client = client
        self.watchdog = watchdog
        self.registration = Registration(
            join_secret=settings.secret,
            protocol_version=PROTOCOL_VERSION,
            nonce=str(uuid4()),
            url=settings.plugin_url,
            manifest=manifest,
        )
        self.session: Registered | None = None
        self.incompatible = False
        self._wake = asyncio.Event()
        self.ready = asyncio.Event()
        self._delay = 1

    def authorized(self, header: str) -> bool:
        scheme, _, token = header.partition(" ")
        return bool(
            self.session
            and scheme.lower() == "bearer"
            and secrets.compare_digest(
                token.encode(), self.session.session_token.encode()
            )
        )

    def invalidate(self, session: Registered):
        if self.session is session:
            self.session = None
            self.ready.clear()
            self._wake.set()

    async def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        current = self.session
        if not current:
            raise PluginError("unregistered", "Host unavailable", retryable=True)
        result = await self.client.request(
            method,
            path,
            headers={"Authorization": "Bearer " + current.session_token},
            **kwargs,
        )
        if result.status_code == 401:
            self.invalidate(current)
        return result

    def _incompatible(self) -> int:
        self.incompatible = True
        logger.error("Incompatible protocol major; retrying in five minutes")
        return 300

    async def step(self) -> int:
        try:
            if self.session is None:
                response = await self.client.post(
                    "/host/register", json=self.registration.model_dump(mode="json")
                )
                if response.status_code == 409:
                    return self._incompatible()
                response.raise_for_status()
                payload = response.json()
                # Reject a different major even if its remaining capabilities have
                # an unfamiliar shape. Never install the token before validation.
                if isinstance(payload, dict) and isinstance(payload.get("host"), dict):
                    version = payload["host"].get("protocol_version")
                    if isinstance(version, str) and not compatible(version):
                        return self._incompatible()
                self.session = Registered.model_validate(payload)
                self.incompatible = False
                self.ready.set()
                logger.info(
                    "Registered with host version=%s protocol=%s",
                    self.session.host.host_version,
                    self.session.host.protocol_version,
                )
            else:
                session = self.session
                beat = Heartbeat(
                    nonce=self.registration.nonce, calls=self.watchdog.snapshot()
                )
                response = await self.request(
                    "POST", "/host/heartbeat", json=beat.model_dump(mode="json")
                )
                if response.status_code == 401:
                    return 0
                response.raise_for_status()
                if (
                    HeartbeatResponse.model_validate_json(response.content).host_boot_id
                    != session.host.host_boot_id
                ):
                    self.invalidate(session)
                    return 0
        except (httpx.HTTPError, ValueError, PluginError) as exc:
            delay = self._delay
            self._delay = min(delay * 2, 15 if self.session else 60)
            reason = type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                reason = f"HTTP {exc.response.status_code}"
            logger.warning("Host exchange failed (%s), retry in %ss", reason, delay)
            return delay
        self._delay = 1
        return 15

    async def run(self):
        while True:
            self._wake.clear()
            start = asyncio.get_running_loop().time()
            delay = await self.step()
            if not delay:
                continue
            try:
                async with asyncio.timeout_at(start + delay):
                    await self._wake.wait()
            except TimeoutError:
                pass

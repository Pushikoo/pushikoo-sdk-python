import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic

import httpx
import pytest
import yaml

from pushikoo_sdk import PROTOCOL_VERSION, Getter
from pushikoo_sdk.host import Host, Settings
from pushikoo_sdk.models import Call, Incompatible
from pushikoo_sdk.testing import FakeHost, plugin_client
from pushikoo_sdk.watchdog import Watchdog


def test_declared_protocol_matches_both_openapi_documents():
    root = Path(__file__).resolve().parents[1] / "protocol"
    for name in ("host-api.yaml", "plugin-api.yaml"):
        api = yaml.safe_load((root / name).read_text(encoding="utf-8"))
        assert api["info"]["version"] == PROTOCOL_VERSION


class Empty(Getter):
    name = "test"
    version = "1"

    def list(self, ctx):
        return []

    def fetch(self, ctx, ids):
        return []


def call(key, seconds):
    return Call(
        call_id=key,
        operation="/getter/list",
        instance_id="id",
        deadline=datetime.now(UTC) + timedelta(seconds=seconds),
    )


@pytest.mark.parametrize("event", ["boot", "401"])
async def test_reregister(event):
    fake = FakeHost()
    cfg = Settings("http://host", "http://plugin", fake.secret)
    async with httpx.AsyncClient(
        base_url=cfg.url, transport=httpx.ASGITransport(app=fake.app)
    ) as client:
        service = Host(cfg, Empty().manifest(), client, Watchdog())
        assert await service.step() == 15
        first = fake.token
        assert service.authorized("Bearer " + first)
        assert not service.authorized("Bearer " + fake.secret)
        with service.watchdog.track(call("a", 60)):
            assert await service.step() == 15
            assert fake.calls == service.watchdog.snapshot()
        fake.protocol_version = "1.3.0"
        if event == "boot":
            fake.boot_id = "restart"
        else:
            fake.token = None
        assert await service.step() == 0
        assert not service.authorized("Bearer " + first)
        assert await service.step() == 15
        assert fake.registrations[0] == fake.registrations[1]
        assert fake.token != first
        assert service.session.host.host_boot_id == fake.boot_id
        assert service.session.host.protocol_version == "1.3.0"
        assert (
            service.registration.nonce
            != Host(cfg, Empty().manifest(), client, Watchdog()).registration.nonce
        )


@pytest.mark.parametrize(
    ("version", "minor"),
    [
        ("1.0.0", 0),
        ("1.0.99", 0),
        ("1.2.0", 2),
        ("1.10.0", 10),
        ("1.10.3-rc.2+build.42", 10),
    ],
)
async def test_protocol_version_in_registration_and_context(version, minor):
    class Probe(Empty):
        def list(self, ctx):
            assert "protocol" not in ctx.host.model_dump()
            assert ctx.host_protocol_version == ctx.host.protocol_version == version
            assert ctx.supports_protocol_minor(0)
            assert ctx.supports_protocol_minor(minor)
            assert not ctx.supports_protocol_minor(minor + 1)
            assert ctx.supports_protocol_minor(2) == (minor >= 2)
            with pytest.raises(ValueError):
                ctx.supports_protocol_minor(-1)
            return []

    fake = FakeHost(protocol_version=version)
    async with plugin_client(Probe(), host=fake) as test:
        (request,) = fake.registrations
        assert "protocol" not in request.model_dump()
        assert request.protocol_version == PROTOCOL_VERSION == "1.1.0"
        assert not test.app.state.host.incompatible
        assert (await test.call("/getter/list")).json() == []


@pytest.mark.parametrize("version", [None, 1, "1", "1.2", "01.2.3", "v1.0.0"])
async def test_missing_or_invalid_semver_cannot_open_session(version):
    def malformed(request):
        data = json.loads(request.content)
        assert "protocol" not in data and data["protocol_version"] == PROTOCOL_VERSION
        host = {
            "host_version": "test",
            "host_boot_id": "test",
            "markdown": "pushikoo-md-1",
            "max_upload_bytes": 1,
            "public_url_enabled": False,
            "ui_proxy_enabled": False,
            "protocol": 1,
        }
        if version is not None:
            host["protocol_version"] = version
        return httpx.Response(200, json={"session_token": "unused", "host": host})

    async with httpx.AsyncClient(
        base_url="http://host", transport=httpx.MockTransport(malformed)
    ) as client:
        service = Host(
            Settings("http://host", "http://plugin", "test"),
            Empty().manifest(),
            client,
            Watchdog(),
        )
        assert await service.step() == 1
        assert not service.ready.is_set() and service.session is None


async def test_incompatible_major_retries_then_recovers():
    fake = FakeHost(protocol_version="2.0.0")
    cfg = Settings("http://host", "http://plugin", fake.secret)
    async with httpx.AsyncClient(
        base_url=cfg.url, transport=httpx.ASGITransport(app=fake.app)
    ) as client:
        service = Host(cfg, Empty().manifest(), client, Watchdog())
        body = service.registration.model_dump(mode="json")
        response = await client.post("/host/register", json=body)
        assert response.status_code == 409
        assert (
            Incompatible.model_validate_json(response.content).protocol_version
            == "2.0.0"
        )
        assert "host_protocol" not in response.json()
        for _ in range(2):
            assert await service.step() == 300
            assert service.incompatible and not service.ready.is_set()
            assert service.session is None
        fake.protocol_version = "1.4.0"
        assert await service.step() == 15
        assert service.ready.is_set() and not service.incompatible


async def test_wrong_major_in_success_response_never_opens_session():
    def mismatch(request):
        return httpx.Response(
            200,
            json={
                "session_token": "unused",
                "host": {"protocol_version": "2.5.0"},
            },
        )

    async with httpx.AsyncClient(
        base_url="http://host", transport=httpx.MockTransport(mismatch)
    ) as client:
        service = Host(
            Settings("http://host", "http://plugin", "test"),
            Empty().manifest(),
            client,
            Watchdog(),
        )
        assert await service.step() == 300
        assert service.incompatible and not service.ready.is_set()
        assert service.session is None


async def test_files_401_wakes_loop():
    async with plugin_client(Empty()) as test:
        host = test.app.state.host
        test.host.token = None
        assert (await host.request("GET", "/host/files/missing")).status_code == 401
        await asyncio.wait_for(host.ready.wait(), 1)
        assert len(test.host.registrations) == 2


async def test_backoff():
    replies = iter([None, 500, 503, 409])

    def fail(request):
        code = next(replies)
        if not code:
            raise httpx.ConnectError("offline")
        return httpx.Response(code)

    async with httpx.AsyncClient(
        base_url="http://host", transport=httpx.MockTransport(fail)
    ) as client:
        host = Host(
            Settings("http://host", "http://plugin", "test"),
            Empty().manifest(),
            client,
            Watchdog(),
        )
        assert [await host.step() for _ in range(4)] == [1, 2, 4, 300]


async def test_watchdog():
    exits = []
    guard = Watchdog(terminate=exits.append)
    async with plugin_client(Empty(), watchdog=guard) as test:
        with guard.track(call("hung", 10)), guard.track(call("good", 60)):
            now = monotonic()
            guard.tick(now + 14)
            assert (await test.client.get("/health")).status_code == 200
            guard.tick(now + 16)
            for response in (
                await test.client.get("/health"),
                await test.call("/getter/list"),
                await test.migrate_config("plugin", 1, {}),
            ):
                assert response.status_code == 503
                assert response.json() == {
                    "code": "draining",
                    "message": "Plugin restarting",
                    "retryable": True,
                }
            unauthorized = await test.client.get(
                "/health", headers={"Authorization": ""}
            )
            assert unauthorized.status_code == 401
            assert unauthorized.json()["code"] == "unauthorized"
            guard.tick(now + 25)
            assert exits == []
            guard.tick(now + 26)
            assert exits == [1]


def test_watchdog_early_exit():
    exits = []
    guard = Watchdog(terminate=exits.append)
    with guard.track(call("hung", -1)):
        with guard.track(call("ok", 60)):
            guard.tick(monotonic())
        guard.tick(monotonic())
        assert exits == [1]

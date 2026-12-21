import asyncio
from datetime import UTC, datetime, timedelta
from time import monotonic

import httpx
import pytest

from pushikoo_sdk import Getter
from pushikoo_sdk.host import Host, Settings
from pushikoo_sdk.models import Call
from pushikoo_sdk.testing import FakeHost, plugin_client
from pushikoo_sdk.watchdog import Watchdog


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
        assert (
            service.registration.nonce
            != Host(cfg, Empty().manifest(), client, Watchdog()).registration.nonce
        )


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

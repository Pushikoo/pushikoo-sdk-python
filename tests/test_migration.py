import asyncio
import logging
import secrets

import pytest
from pydantic import BaseModel, Field, SecretStr, ValidationError

from pushikoo_sdk import PluginError, Pusher
from pushikoo_sdk.testing import plugin_client


class Account(BaseModel):
    token: SecretStr
    region: str = "local"


class Config(BaseModel):
    accounts: dict[str, Account]
    timeout: int = Field(5, gt=0)


class Instance(BaseModel):
    user_id: str
    active: bool = True


class Demo(Pusher):
    name = "migration-test"
    version = "5.0.1"
    CONFIG_VERSION = 3
    config_model = Config
    instance_config_model = Instance

    def push(self, ctx, message):
        raise AssertionError("migration must never deliver")


class Renamed(Demo):
    def migrate_config(self, scope, from_version, config):
        # The sync hook must not run on the event loop thread.
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        if scope == "plugin" and from_version < 2 and "api_key" in config:
            config["accounts"] = {"bot": {"token": config.pop("api_key")}}
        if scope == "instance" and from_version < 3 and "uid" in config:
            config["user_id"] = config.pop("uid")
        return config


@pytest.mark.parametrize("version", [0, -1, 1.5, True, "1"])
def test_manifest_requires_positive_integer_config_version(version):
    class Bad(Demo):
        CONFIG_VERSION = version

    with pytest.raises(ValidationError):
        Bad().manifest()


async def test_default_fills_nested_defaults_and_preserves_input(caplog):
    caplog.set_level(logging.DEBUG)
    token = secrets.token_urlsafe()
    config = {"accounts": {"bot": {"token": token, "extra": "kept"}}}
    async with plugin_client(Demo()) as test:
        assert test.host.registrations[0].manifest.config_version == 3
        assert (await test.client.get("/manifest")).json()["config_version"] == 3
        result = await test.migrate_config("plugin", 1, config)
        assert result.status_code == 200
        assert result.json() == {
            "config": {
                "accounts": {
                    "bot": {"token": token, "region": "local", "extra": "kept"}
                },
                "timeout": 5,
            }
        }
        again = await test.migrate_config("plugin", 1, result.json()["config"])
        assert again.json() == result.json()
        instance = await test.migrate_config("instance", 2, {"user_id": "42"})
        assert instance.json() == {"config": {"user_id": "42", "active": True}}
    assert token not in caplog.text


async def test_sync_hook_migrates_either_scope_idempotently(caplog):
    caplog.set_level(logging.DEBUG)
    token = secrets.token_urlsafe()
    async with plugin_client(Renamed()) as test:
        response = await test.migrate_config("plugin", 1, {"api_key": token})
        plugin = response.json()["config"]
        assert plugin == {
            "accounts": {"bot": {"token": token, "region": "local"}},
            "timeout": 5,
        }
        assert (
            await test.migrate_config("plugin", 1, plugin)
        ).json() == response.json()
        instance = await test.migrate_config("instance", 2, {"uid": "u"})
        assert instance.json() == {"config": {"user_id": "u", "active": True}}
        assert not test.host.calls and not test.host.files
    assert token not in caplog.text


@pytest.mark.parametrize("invalid", [None, [], {"timeout": 0}, {"timeout": "5"}])
async def test_invalid_hook_output_is_permanent_and_redacted(invalid, caplog):
    caplog.set_level(logging.DEBUG)
    token = secrets.token_urlsafe()

    class Broken(Demo):
        async def migrate_config(self, scope, from_version, config):
            if isinstance(invalid, dict):
                return {**invalid, "accounts": {"bot": {"token": config["key"]}}}
            return invalid

    async with plugin_client(Broken()) as test:
        response = await test.migrate_config("plugin", 1, {"key": token})
        assert response.status_code == 400
        assert response.json()["code"] == "invalid_config"
        assert response.json()["retryable"] is False
        assert token not in response.text
    assert token not in caplog.text


async def test_async_hook_retry_and_error_redaction(caplog):
    caplog.set_level(logging.DEBUG)
    token = secrets.token_urlsafe()

    class Busy(Demo):
        async def migrate_config(self, scope, from_version, config):
            if from_version == 1:
                raise PluginError("busy", "Try later", retryable=True)
            raise ValueError(config["key"])

    async with plugin_client(Busy()) as test:
        response = await test.migrate_config("plugin", 1, {"key": token})
        assert response.status_code == 502
        assert response.json() == {
            "code": "busy",
            "message": "Try later",
            "retryable": True,
        }
        result = await test.migrate_config("plugin", 2, {"key": token})
        assert result.status_code == 400 and token not in result.text
        assert not result.json()["retryable"]
    assert token not in caplog.text


async def test_unexpected_hook_failure_does_not_log_secrets(caplog):
    caplog.set_level(logging.DEBUG)
    token = secrets.token_urlsafe()

    class Crashed(Demo):
        def migrate_config(self, scope, from_version, config):
            raise RuntimeError(config["key"])

    async with plugin_client(Crashed()) as test:
        response = await test.migrate_config("plugin", 1, {"key": token})
        assert response.status_code == 500
        assert not response.json()["retryable"]
        assert token not in response.text
    assert token not in caplog.text


async def test_current_config_round_trip_without_a_hook():
    class Initial(Pusher):
        name = "initial"
        version = "0.2.0"

        def push(self, ctx, message):
            pass

    async with plugin_client(Initial()) as test:
        assert test.host.registrations[0].manifest.config_version == 1
        for scope in ("plugin", "instance"):
            response = await test.migrate_config(scope, 1, {})
            assert response.status_code == 200
            assert response.json() == {"config": {}}


async def test_migration_requires_session_and_well_formed_payload(caplog):
    caplog.set_level(logging.DEBUG)
    token = secrets.token_urlsafe()
    async with plugin_client(Demo()) as test:
        payload = {"scope": "plugin", "from_version": 1, "config": {"key": token}}
        bad_session = await test.client.post(
            "/config/migrate", json=payload, headers={"Authorization": ""}
        )
        assert bad_session.status_code == 401
        for change in [
            {"scope": "wrong"},
            {"from_version": 0},
            {"from_version": True},
            {"config": [token]},
        ]:
            response = await test.client.post("/config/migrate", json=payload | change)
            assert response.status_code == 422 and token not in response.text
        newer = await test.migrate_config("instance", 4, {"user_id": "u"})
        assert newer.status_code == 400 and not newer.json()["retryable"]
    assert token not in caplog.text

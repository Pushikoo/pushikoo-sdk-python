import asyncio
from datetime import UTC, datetime
from threading import get_ident
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from pushikoo_sdk import (
    ActionRequired,
    Dropped,
    Fetched,
    Getter,
    Gone,
    Message,
    PluginError,
    Processer,
    Pusher,
)
from pushikoo_sdk.testing import plugin_client


class Account(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "x-i18n": {
                "zh": {"title": "账户", "description": "账户凭据"},
                "en": {"title": "Account", "description": "Account credentials"},
                "ja": {"title": "アカウント", "description": "アカウント認証情報"},
            }
        }
    )

    password: str | None = Field(
        None,
        json_schema_extra={
            "writeOnly": True,
            "x-i18n": {
                "zh": {"title": "密码", "description": "账户密码"},
                "en": {"title": "Password", "description": "Account password"},
                "ja": {"title": "パスワード", "description": "アカウントのパスワード"},
            },
        },
    )


class Config(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "x-i18n": {
                "zh": {"title": "配置", "description": "插件配置"},
                "en": {"title": "Configuration", "description": "Plugin configuration"},
                "ja": {"title": "設定", "description": "プラグイン設定"},
            }
        }
    )

    accounts: dict[str, Account] = Field(
        json_schema_extra={
            "x-i18n": {
                "zh": {"title": "账户", "description": "按名称保存的账户"},
                "en": {"title": "Accounts", "description": "Accounts stored by name"},
                "ja": {
                    "title": "アカウント",
                    "description": "名前別に保存したアカウント",
                },
            }
        }
    )
    tokens: dict[
        str,
        Annotated[
            str,
            Field(
                json_schema_extra={
                    "writeOnly": True,
                    "x-i18n": {
                        "zh": {"title": "令牌", "description": "访问令牌"},
                        "en": {"title": "Token", "description": "Access token"},
                        "ja": {"title": "トークン", "description": "アクセストークン"},
                    },
                }
            ),
        ],
    ] = Field(default_factory=dict)


class Demo(Getter):
    name = "demo"
    version = "1"
    ui = APIRouter()
    config_model = Config
    instance_config_model = Account

    @ui.get("/")
    async def index(request: Request):
        return request.url_for("index").path

    def list(self, ctx):
        assert get_ident() != self.main_thread
        assert ctx.config.accounts["user"].password == "sample"
        assert ctx.instance_config.password == "other"
        assert ctx.plugin_dir.parent == ctx.instance_dir.parent.parent
        assert ctx.instance_dir.is_dir()
        assert ctx.plugin_dir.is_dir()
        return ["a", "b"]

    async def fetch(self, ctx, ids):
        if ids[0] == "a":
            raise ActionRequired(
                "login", ctx.public_ui_url + "login" if ctx.public_ui_url else None
            )
        if ids[0] == "b":
            raise PluginError("busy", "Try later", retryable=True)
        if ids[0] == "c":
            raise RuntimeError("do not disclose")
        if ids[0] == "d":
            return [Gone(id="d")]
        if ids[0] == "f":
            raise ActionRequired(
                "blocked",
                ctx.public_ui_url + "login" if ctx.public_ui_url else None,
                retryable=False,
            )
        return [
            Fetched(
                id=ids[0],
                covers=ids,
                message=Message(source_id=ids[0], ts=datetime.now(UTC), body="test"),
            )
        ]


CTX = {
    "config": {"accounts": {"user": {"password": "sample"}}},
    "instance_config": {"password": "other"},
    "instance_id": "../../outside",
}


def test_schema_preserves_i18n_and_secret_metadata():
    manifest = Demo().manifest().model_dump(mode="json")
    config = manifest["config_schema"]
    account = config["$defs"]["Account"]
    password = account["properties"]["password"]
    token = config["properties"]["tokens"]["additionalProperties"]
    assert set(config["x-i18n"]) == {"zh", "en", "ja"}
    assert set(account["x-i18n"]) == {"zh", "en", "ja"}
    assert set(config["properties"]["accounts"]["x-i18n"]) == {"zh", "en", "ja"}
    for secret in (password, token):
        assert secret["writeOnly"] is True
        assert set(secret["x-i18n"]) == {"zh", "en", "ja"}
        assert "default" not in secret and "examples" not in secret


async def test_auth_and_ui():
    plugin = Demo()
    plugin.main_thread = get_ident()
    async with plugin_client(plugin) as test:
        for path in ["/health", "/manifest", "/ui/"]:
            assert (
                await test.client.get(path, headers={"Authorization": "Bearer wrong"})
            ).status_code == 401
        assert (
            await test.client.get(
                "/ui/", headers={"X-Forwarded-Prefix": "/plugins/demo"}
            )
        ).json() == "/plugins/demo/ui/"
        assert (await test.client.post("/pusher/push")).status_code == 404
        assert (await test.call("/getter/list", context=CTX)).json() == ["a", "b"]
        invalid = await test.call("/getter/list")
        assert invalid.status_code == 400
        assert invalid.json()["code"] == "invalid_config"
        assert invalid.json()["retryable"] is False
        manifest = (await test.client.get("/manifest")).json()
        assert manifest["config_schema"]["$defs"]["Account"]["properties"]["password"][
            "writeOnly"
        ]
        assert manifest["config_schema"]["properties"]["tokens"][
            "additionalProperties"
        ]["writeOnly"]
        assert manifest["instance_config_schema"]["properties"]["password"]["writeOnly"]
        assert manifest["ui"]


async def test_errors_and_partition():
    async with plugin_client(Demo()) as test:

        async def fetch(*ids, **context):
            return await test.call("/getter/fetch", context={**CTX, **context}, ids=ids)

        login = await fetch("a", public_ui_url="https://site/ui/")
        assert login.status_code == 502
        assert login.json() == {
            "code": "action_required",
            "message": "login",
            "retryable": True,
            "action_url": "https://site/ui/login",
        }
        assert "action_url" not in (await fetch("a")).json()
        blocked = await fetch("f", public_ui_url="https://site/ui/")
        assert blocked.status_code == 400
        assert blocked.json() == {
            "code": "action_required",
            "message": "blocked",
            "retryable": False,
            "action_url": "https://site/ui/login",
        }
        assert "do not disclose" not in (await fetch("c")).text
        assert (await fetch("d", "e")).status_code == 500
        assert (await fetch("d", "d")).status_code == 422
        assert (await fetch()).status_code == 422
        assert (await fetch("e", "d")).json()["results"][0]["covers"] == ["e", "d"]


async def test_retryable_error_is_not_drain():
    async with plugin_client(Demo()) as test:
        response = await test.call("/getter/fetch", context=CTX, ids=["b"])
        assert response.status_code == 502
        assert response.json() == {
            "code": "busy",
            "message": "Try later",
            "retryable": True,
        }
        assert (await test.client.get("/health")).status_code == 200
        assert (
            await test.call("/getter/fetch", context=CTX, ids=["d"])
        ).status_code == 200


async def test_http_exception_cannot_signal_drain():
    class Upstream(Demo):
        def list(self, ctx):
            raise HTTPException(503, "upstream details")

    async with plugin_client(Upstream()) as test:
        response = await test.call("/getter/list", context=CTX)
        assert response.status_code == 502
        assert response.json() == {
            "code": "http_error",
            "message": "HTTP request failed",
            "retryable": False,
        }


class Files(Processer):
    name = "files"
    version = "1"

    def process(self, ctx, message):
        if not ctx.files:
            return Dropped()
        uri = "pushikoo://files/" + next(iter(ctx.files))
        assert ctx.public_url(uri) == "https://public/file"
        data = ctx.download_sync(uri)
        message.body = ctx.upload_sync("file.txt", data, "text/plain")
        return message


async def test_files():
    async with plugin_client(Files()) as test:
        msg = Message(source_id="1", body="test", ts=datetime.now(UTC))
        path = "/processer/process"
        assert (await test.call(path, message=msg)).json() == {"result": "drop"}
        key = test.host.add_file(b"content")
        info = test.host.info(key) | {"public_url": "https://public/file"}
        context = {"call_id": "c", "files": {key: info}}
        result = (await test.call(path, message=msg, context=context)).json()
        assert test.host.files[result["message"]["body"].split("/")[-1]] == (
            b"content",
            "text/plain",
            "c",
        )
        info["internal_url"] = "https://public/file"
        assert (await test.call(path, message=msg, context=context)).json()[
            "code"
        ] == "invalid_file_url"


async def test_inflight():
    started = asyncio.Event()
    done = asyncio.Event()

    class Slow(Pusher):
        name = "slow"
        version = "1"

        async def push(self, ctx, message):
            started.set()
            await done.wait()

    async with plugin_client(Slow()) as test:
        msg = Message(source_id="1", body="test", ts=datetime.now(UTC))
        task = asyncio.create_task(test.call("/pusher/push", message=msg))
        await asyncio.wait_for(started.wait(), 2)
        host = test.app.state.host
        await host.step()
        assert test.host.calls[0].operation == "/pusher/push"
        done.set()
        assert (await task).json() == {"result": "ok"}
        assert not host.watchdog.snapshot()

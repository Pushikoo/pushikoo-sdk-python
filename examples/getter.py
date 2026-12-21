from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field

from pushikoo_sdk import Error, Fetched, FetchError, Getter, Gone, Message, create_app
from pushikoo_sdk.markdown import escape


class Config(BaseModel):
    tokens: dict[str, Annotated[str, Field(json_schema_extra={"writeOnly": True})]] = (
        Field(default_factory=dict)
    )


class Instance(BaseModel):
    greeting: str = "Hello"


class Example(Getter):
    name = "pushikoo-example-getter"
    version = "0.2.0"
    CONFIG_VERSION = 2
    config_model = Config
    instance_config_model = Instance
    ui = APIRouter()

    @ui.get("/")
    async def index():
        return {"page": "Example"}

    def migrate_config(self, scope, from_version, config):
        # Version 2 renamed the instance field; plugin-level config is unchanged.
        if scope == "instance" and from_version < 2 and "salutation" in config:
            config = config.copy()
            old = config.pop("salutation")
            config.setdefault("greeting", old)
        return config

    def list(self, ctx):
        return ["1", "2", "deleted", "later"]

    async def fetch(self, ctx, ids):
        results = []
        live = [i for i in ids if i not in ("deleted", "later")]
        if live:
            uri = await ctx.upload("hello.txt", b"hello", "text/plain")
            msg = Message(
                source_id=live[0],
                ts=datetime.now(UTC),
                body=escape(ctx.instance_config.greeting) + f" [hello]({uri})",
            )
            results.append(Fetched(id=live[0], covers=live, message=msg))
        if "deleted" in ids:
            results.append(Gone(id="deleted"))
        if "later" in ids:
            results.append(
                FetchError(
                    id="later",
                    error=Error(code="busy", message="Try later", retryable=True),
                )
            )
        return results


app = create_app(Example())

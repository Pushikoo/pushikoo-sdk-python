from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from pydantic import BaseModel

from .models import Dropped, Fetched, FetchError, Gone, Manifest, Message

if TYPE_CHECKING:
    from .context import CallContext


class EmptyConfig(BaseModel):
    pass


def _schema(model: type[BaseModel]) -> dict:
    schema = model.model_json_schema(mode="validation")
    if schema.get("type") != "object":
        raise ValueError("Config must be an object")

    def visit(node) -> bool:
        if not isinstance(node, dict):
            return False
        sensitive = bool(node.get("writeOnly"))
        if sensitive:
            types = {s.get("type") for s in node.get("anyOf", [node])}
            if "string" not in types or not types <= {"string", "null"}:
                raise ValueError("writeOnly requires a string")
        for key in ("$defs", "properties", "patternProperties"):
            for child in node.get(key, {}).values():
                sensitive |= visit(child)
        for key in ("items", "additionalProperties"):
            sensitive |= visit(node.get(key))
        for key in ("anyOf", "allOf", "oneOf", "prefixItems"):
            for child in node.get(key, []):
                sensitive |= visit(child)
        # A parent default can include credentials nested behind a local $ref.
        if sensitive or "$ref" in node:
            node.pop("default", None)
            node.pop("examples", None)
            return True
        return False

    visit(schema)
    return schema


class Plugin(ABC):
    name: ClassVar[str]
    version: ClassVar[str]
    CONFIG_VERSION: ClassVar[int] = 1
    config_model: ClassVar[type[BaseModel]] = EmptyConfig
    instance_config_model: ClassVar[type[BaseModel]] = EmptyConfig
    default_timeout_seconds: ClassVar[float] = 60
    ui: Any = None  # FastAPI APIRouter

    def migrate_config(
        self,
        scope: Literal["plugin", "instance"],
        from_version: int,
        config: dict[str, Any],
    ) -> Result[dict[str, Any]]:
        """Return current config without I/O. The SDK fills defaults and validates."""
        return config

    def manifest(self) -> Manifest:
        roles = [
            name
            for role, name in (
                (Getter, "getter"),
                (Processer, "processer"),
                (Pusher, "pusher"),
            )
            if isinstance(self, role)
        ]
        if len(roles) != 1:
            raise TypeError("Expected exactly one role")
        return Manifest(
            name=self.name,
            version=self.version,
            role=roles[0],
            config_version=self.CONFIG_VERSION,
            config_schema=_schema(self.config_model),
            instance_config_schema=_schema(self.instance_config_model),
            ui=self.ui is not None,
            default_timeout_seconds=self.default_timeout_seconds,
        )


type Result[T] = T | Awaitable[T]
type FetchItem = Fetched | Gone | FetchError


class Getter(Plugin):
    @abstractmethod
    def list(self, ctx: CallContext) -> Result[list[str]]: ...
    @abstractmethod
    def fetch(self, ctx: CallContext, ids: list[str]) -> Result[list[FetchItem]]: ...


class Processer(Plugin):
    @abstractmethod
    def process(
        self, ctx: CallContext, message: Message
    ) -> Result[Message | Dropped]: ...


class Pusher(Plugin):
    @abstractmethod
    def push(self, ctx: CallContext, message: Message) -> Result[None]: ...

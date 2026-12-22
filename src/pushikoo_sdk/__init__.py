"""Pushikoo HTTP plugin SDK. ASGI dependencies are optional until create_app()."""

from typing import TYPE_CHECKING

from .errors import ActionRequired, PluginError
from .models import Author, Dropped, Error, Fetched, FetchError, Gone, Message
from .plugin import Getter, Plugin, Processer, Pusher
from .protocol import PROTOCOL_VERSION

if TYPE_CHECKING:
    from fastapi import FastAPI


def create_app(plugin: Plugin) -> "FastAPI":
    from .logs import configure
    from .server import build_app

    configure(type(plugin).__module__.partition(".")[0])
    return build_app(plugin)


__all__ = [
    "PROTOCOL_VERSION",
    "ActionRequired",
    "Author",
    "Dropped",
    "Error",
    "Fetched",
    "FetchError",
    "Getter",
    "Gone",
    "Message",
    "PluginError",
    "Processer",
    "Pusher",
    "create_app",
]

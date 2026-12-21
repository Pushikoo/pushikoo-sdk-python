"""Pushikoo HTTP plugin SDK. ASGI dependencies are optional until create_app()."""

from typing import TYPE_CHECKING

from .errors import ActionRequired, PluginError
from .models import Author, Dropped, Error, Fetched, FetchError, Gone, Message
from .plugin import Getter, Plugin, Processer, Pusher

if TYPE_CHECKING:
    from fastapi import FastAPI


def create_app(plugin: Plugin) -> "FastAPI":
    from .server import build_app

    return build_app(plugin)


__all__ = [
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

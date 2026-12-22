"""Container output of a plugin: one JSON object per line, like the host."""

import json
import logging
import traceback
from contextvars import ContextVar

# Middleware and endpoint run in different tasks, so they share one mutable record.
current: ContextVar[dict | None] = ContextVar("pushikoo_call", default=None)


def exception_summary(exc):
    entries = []
    seen = set()

    def walk(current):
        if current is None or id(current) in seen:
            return
        seen.add(id(current))
        frames = []
        if current.__traceback__ is not None:
            for frame, lineno in traceback.walk_tb(current.__traceback__):
                code = frame.f_code
                frames.append(f"{code.co_filename}:{lineno} {code.co_name}")
        cls = type(current)
        name = (
            cls.__qualname__
            if cls.__module__ == "builtins"
            else f"{cls.__module__}.{cls.__qualname__}"
        )
        entries.append((name, frames))
        if isinstance(current, BaseExceptionGroup):
            for child in current.exceptions:
                walk(child)
        cause = current.__cause__
        if cause is None and not current.__suppress_context__:
            cause = current.__context__
        walk(cause)

    walk(exc)
    excess = sum(len(frames) for _, frames in entries) - 50
    for _, frames in entries:
        if excess <= 0:
            break
        drop = min(excess, len(frames))
        del frames[:drop]
        excess -= drop
    lines = []
    for name, frames in entries:
        lines.append(name)
        lines.extend(f"  {frame}" for frame in frames)
    return "\n".join(lines)


class JSONFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if call := current.get():
            payload.update(call)
        if locations := getattr(record, "locations", None):
            payload["exception"] = locations
        elif record.exc_info and record.exc_info[1] is not None:
            # Types and frame locations only: exception messages, source lines and
            # locals can contain URLs, config values or message content.
            payload["exception"] = exception_summary(record.exc_info[1])
        return json.dumps(payload, ensure_ascii=False)


def configure(package: str):
    """Log the SDK and the plugin package from INFO, everything else from WARNING."""
    root = logging.getLogger()
    if root.handlers:
        return  # The plugin or a test runner has set up logging itself.
    handler = logging.StreamHandler()
    handler.setFormatter(JSONFormatter())
    root.addHandler(handler)
    # Third-party INFO records can contain full URLs with tokens.
    for name in ("pushikoo_sdk", package):
        logging.getLogger(name).setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        server = logging.getLogger(name)
        server.handlers.clear()
        server.propagate = True
    # The SDK logs requests itself, without the query string.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

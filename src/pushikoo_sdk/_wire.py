"""Validators used by generated aliases. Never normalize URLs or reorder IDs."""

from urllib.parse import urlsplit
from uuid import UUID


def uri(value: str) -> str:
    if not urlsplit(value).scheme or any(c.isspace() for c in value):
        raise ValueError("Expected absolute URI")
    return value


def uuid_string(value: str) -> str:
    if str(UUID(value)) != value.lower():
        raise ValueError("Expected hyphenated UUID")
    return value


def unique(values: list[str]) -> list[str]:
    if len(set(values)) != len(values):
        raise ValueError("Duplicate IDs")
    return values

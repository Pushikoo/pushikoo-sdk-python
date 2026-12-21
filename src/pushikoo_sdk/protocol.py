"""Version of the HTTP protocol, independent of SDK, plugin and host releases."""

from typing import Final

from semver import Version

PROTOCOL_VERSION: Final = "1.0.0"


def compatible(version: str, *, local: str = PROTOCOL_VERSION) -> bool:
    """Only the protocol major constrains registration."""
    return Version.parse(version).major == Version.parse(local).major

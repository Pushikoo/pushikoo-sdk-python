from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

import httpx
from anyio import from_thread
from pydantic import BaseModel
from semver import Version

from .errors import PluginError
from .host import Host
from .models import Capabilities, Context, FileInfo, MessageContext, Uploaded


def data_dir(root: Path, instance_id: str | None = None) -> Path:
    # Instance IDs are opaque strings; never treat them as path components.
    if instance_id is None:
        path = root / "plugin"
    else:
        path = root / "instances" / sha256(instance_id.encode()).hexdigest()
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass(repr=False)
class CallContext[C: BaseModel, I: BaseModel]:
    raw: Context | MessageContext
    config: C
    instance_config: I
    host: Capabilities
    _client: Host = field(repr=False)

    @property
    def host_protocol_version(self) -> str:
        """Full protocol version negotiated at registration."""
        return self.host.protocol_version

    def supports_protocol_minor(self, minor: int) -> bool:
        """Can we assume an addition introduced in this minor of the current major?"""
        if type(minor) is not int or minor < 0:
            raise ValueError("Expected a non-negative protocol minor")
        return Version.parse(self.host_protocol_version).minor >= minor

    @property
    def call_id(self):
        return self.raw.call_id

    @property
    def instance_id(self):
        return self.raw.instance_id

    @property
    def deadline(self):
        return self.raw.deadline

    @property
    def proxy(self):
        return self.raw.proxy

    @property
    def public_ui_url(self):
        return self.raw.public_ui_url

    @property
    def timezone(self):
        return self.raw.timezone

    @property
    def files(self):
        return self.raw.files or {}

    @property
    def plugin_dir(self):
        return data_dir(self._client.settings.root)

    @property
    def instance_dir(self):
        return data_dir(self._client.settings.root, self.instance_id)

    def file(self, uri: str) -> FileInfo:
        if uri.startswith("pushikoo://files/") and (
            info := self.files.get(uri.removeprefix("pushikoo://files/"))
        ):
            return info
        raise PluginError("unknown_file", "File not in context")

    def internal_url(self, uri: str) -> str:
        return self.file(uri).internal_url

    def public_url(self, uri: str) -> str | None:
        return self.file(uri).public_url

    async def _transfer(self, method, path, expected, **kwargs):
        try:
            result = await self._client.request(method, path, timeout=30, **kwargs)
        except httpx.HTTPError:
            raise PluginError(
                "file_transfer", "Host unavailable", retryable=True
            ) from None
        if result.status_code != expected:
            raise PluginError(
                "file_transfer",
                f"Host HTTP {result.status_code}",
                retryable=result.status_code in (401, 429) or result.status_code >= 500,
            )
        return result

    async def upload(
        self, filename: str, data: bytes, mime: str = "application/octet-stream"
    ) -> str:
        if len(data) > self.host.max_upload_bytes:
            raise PluginError("file_too_large", "Upload exceeds host limit")
        result = await self._transfer(
            "POST",
            "/host/files",
            201,
            data={"call_id": self.call_id},
            files={"file": (filename, data, mime)},
        )
        saved = Uploaded.model_validate_json(result.content)
        if saved.uri != "pushikoo://files/" + saved.id:
            raise PluginError("invalid_upload", "Inconsistent file ID")
        return saved.uri

    async def download(self, uri: str) -> bytes:
        info = self.file(uri)
        path = "/host/files/" + uri.rsplit("/", 1)[1]
        if info.internal_url != self._client.settings.url.rstrip("/") + path:
            raise PluginError("invalid_file_url", "Unexpected internal URL")
        result = await self._transfer("GET", path, 200)
        if (
            len(result.content) != info.size
            or sha256(result.content).hexdigest() != info.sha256
        ):
            raise PluginError("file_integrity", "File differs from metadata")
        return result.content

    def upload_sync(
        self, filename: str, data: bytes, mime: str = "application/octet-stream"
    ) -> str:
        return from_thread.run(self.upload, filename, data, mime)

    def download_sync(self, uri: str) -> bytes:
        return from_thread.run(self.download, uri)

import json
import logging
import os
import socket
import subprocess
import sys
import time
from uuid import uuid4

import httpx

from pushikoo_sdk import Getter
from pushikoo_sdk.testing import plugin_client

PLUGIN = """
import logging
from pushikoo_sdk import Getter, create_app

logging.getLogger("demo_plugin").info("ready")
logging.getLogger("httpx").info("https://example.org/?token=third-party-secret")


class Demo(Getter):
    name = "demo"
    version = "1"

    def list(self, ctx):
        return []

    def fetch(self, ctx, ids):
        return []


app = create_app(Demo())
logging.getLogger("demo_plugin.api").info("started %s", "now")
logging.getLogger("httpx").info("https://example.org/?token=third-party-secret")
"""


def test_plugin_container_output_is_json(tmp_path):
    (tmp_path / "demo_plugin.py").write_text(PLUGIN, encoding="utf-8")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = tmp_path / "output.txt"
    with log.open("wb") as sink:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "demo_plugin:app", "--port", str(port)],
            cwd=tmp_path,
            env=os.environ
            | {
                "PUSHIKOO_URL": "http://127.0.0.1:1",
                "PUSHIKOO_PLUGIN_URL": f"http://127.0.0.1:{port}",
                "PUSHIKOO_JOIN_SECRET": "join-secret-marker",
                "PUSHIKOO_DATA_DIR": str(tmp_path),
            },
            stdout=sink,
            stderr=subprocess.STDOUT,
        )
    try:
        url = f"http://127.0.0.1:{port}/ui/x?token=query-secret"
        deadline = time.monotonic() + 20
        while b"Host exchange failed" not in log.read_bytes():
            assert time.monotonic() < deadline and process.poll() is None
            time.sleep(0.1)
        assert httpx.get(url, trust_env=False).status_code == 401
    finally:
        process.terminate()
        process.wait(timeout=10)
    output = log.read_text(encoding="utf-8")
    records = [json.loads(line) for line in output.splitlines()]
    assert all(r["timestamp"] and r["level"] and r["logger"] for r in records)
    messages = [(r["logger"], r["message"]) for r in records]
    assert ("demo_plugin.api", "started now") in messages
    assert any("Uvicorn running" in message for _, message in messages)
    assert any("Host exchange failed (ConnectError)" in m for _, m in messages)
    requests = [m for _, m in messages if m.startswith("GET /ui/x 401 ")]
    assert len(requests) == 1
    assert "secret" not in output


async def test_records_of_a_call_carry_its_id_and_crashes_their_location(caplog):
    from pushikoo_sdk.logs import JSONFormatter

    lines = []

    class Capture(logging.Handler):
        def emit(self, record):
            lines.append(json.loads(self.format(record)))

    class Crashed(Getter):
        name = "crashed"
        version = "1"

        def list(self, ctx):
            logging.getLogger("plugin").warning("from the thread pool")
            raise RuntimeError("KEY=exception-secret")

        async def fetch(self, ctx, ids):
            return []

    handler = Capture()
    handler.setFormatter(JSONFormatter())
    root = logging.getLogger()
    caplog.set_level(logging.INFO)
    root.addHandler(handler)
    key = str(uuid4())
    try:
        async with plugin_client(Crashed()) as test:
            assert any("Registered with host" in line["message"] for line in lines)
            lines.clear()
            response = await test.call("/getter/list", context={"call_id": key})
            assert response.status_code == 500
            assert (await test.client.get("/health")).status_code == 200
            assert (await test.client.get("/manifest")).status_code == 200
    finally:
        root.removeHandler(handler)
    lines = [line for line in lines if line["logger"] != "httpx"]
    warning, crash, request, manifest = lines
    assert warning["call_id"] == crash["call_id"] == request["call_id"] == key
    assert "call_id" not in manifest and "GET /manifest 200" in manifest["message"]
    assert crash["exception"].startswith("RuntimeError\n")
    assert "test_logs.py" in crash["exception"] and " list" in crash["exception"]
    assert "POST /getter/list 500" in request["message"]
    assert "exception-secret" not in json.dumps(lines)

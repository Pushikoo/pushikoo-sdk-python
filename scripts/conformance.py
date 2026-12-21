"""Exercise the examples using a separate, locked protocol/conformance project."""

import os
import secrets
import socket
import subprocess
import sys
from pathlib import Path


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    project = Path(sys.argv[1]).resolve() / "conformance"
    for role in ("getter", "processer", "pusher"):
        target, host = port(), port()
        url = f"http://127.0.0.1:{target}"
        env = {
            **os.environ,
            "PUSHIKOO_URL": f"http://127.0.0.1:{host}",
            "PUSHIKOO_JOIN_SECRET": secrets.token_urlsafe(),
            "PUSHIKOO_PLUGIN_URL": url,
        }
        env.pop("VIRTUAL_ENV", None)
        with subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                f"examples.{role}:app",
                "--port",
                str(target),
                "--log-level",
                "warning",
            ],
            env=env,
        ) as server:
            try:
                subprocess.run(
                    [
                        "uv",
                        "run",
                        "--project",
                        str(project),
                        "--python",
                        "3.12",
                        "--locked",
                        "python",
                        str(project / "check.py"),
                        url,
                        "--port",
                        str(host),
                        *(
                            ["--fixture", "examples/fixture.json"]
                            if role == "getter"
                            else []
                        ),
                        *(["--allow-push"] if role == "pusher" else []),
                    ],
                    check=True,
                    env=env,
                    timeout=100,
                )
            finally:
                server.terminate()


if __name__ == "__main__":
    main()

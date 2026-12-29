# Pushikoo Python SDK

Python SDK for [Pushikoo](https://github.com/Pushikoo/Pushikoo) plugins. It implements the plugin side of the [HTTP protocol 1.1.0](https://github.com/Pushikoo/Pushikoo/tree/main/protocol): registration, heartbeat, authentication, configuration migration, request validation, file transfer and Markdown handling. A plugin only implements the methods of its role.

One plugin is one HTTP service with one role and one worker process.

```sh
uv add 'pushikoo-sdk[server]>=0.4,<0.5'   # plugins
uv add 'pushikoo-sdk>=0.4,<0.5'           # models and Markdown only
```

Requires Python 3.12 or later.

## Roles

Save any of these as `main.py` and start it with `uvicorn main:app --port 8000`. Methods can be `def`, which run in a thread pool, or `async def`. Calls for different instances may run concurrently on the same plugin object, so do not keep per-call state on `self`.

### Getter

```python
from datetime import UTC, datetime
from pushikoo_sdk import Fetched, Getter, Message, create_app
from pushikoo_sdk.markdown import escape


class Posts(Getter):
    name = "pushikoo-example-getter"
    version = "0.1.0"

    def list(self, ctx):
        return ["1", "2"]

    async def fetch(self, ctx, ids):
        return [
            Fetched(
                id=i,
                covers=[i],
                message=Message(
                    source_id=i, ts=datetime.now(UTC), body=escape("Post " + i)
                ),
            )
            for i in ids
        ]


app = create_app(Posts())
```

`name` is the distribution name and must not change. `version` is usually `importlib.metadata.version(name)`.

`list` returns ordered, unique, non-empty strings. `fetch` may be called without a preceding `list`. Its results must cover every requested ID exactly once:

| Result | Meaning |
|---|---|
| `Fetched(id="a", covers=["a", "b"], message=msg)` | A message, here combining two IDs. `msg.source_id` must be `"a"`; do not return a separate result for `"b"` |
| `Gone(id="c")` | Deleted or nonexistent. A miss in the plugin's own cache is not `Gone` |
| `FetchError(id="d", error=Error(code="busy", message="Try later", retryable=True))` | Failure of a single ID |

`Message` takes a timezone-aware `ts`, a Markdown `body` and optionally `title`, `author`, `details`, `urls` and `extra`. Do not repeat the title in the body.

### Processer

```python
from pushikoo_sdk import Dropped, Processer, create_app
from pushikoo_sdk.markdown import to_text


class Filter(Processer):
    name = "pushikoo-example-processer"
    version = "0.1.0"

    def process(self, ctx, message):
        if "DROP" in to_text(message.body):
            return Dropped(reason="Matched the filter")
        if message.title:
            message.title = message.title.replace("A", "B")
        return message


app = create_app(Filter())
```

### Pusher

```python
from pushikoo_sdk import Pusher, create_app
from pushikoo_sdk.markdown import to_text


class Console(Pusher):
    name = "pushikoo-example-pusher"
    version = "0.1.0"

    def push(self, ctx, message):
        print("\n\n".join(filter(None, [message.title, to_text(message.body)])))


app = create_app(Console())
```

`push` returns `None` once the message is delivered. On failure it raises an error that reflects what happened to the message:

| Situation | Error |
|---|---|
| Not delivered, may work later: no connection, temporary rejection | `PluginError(code, message, retryable=True)` |
| Not delivered, retrying is pointless | `PluginError(code, message, retryable=False)` |
| Unknown: read timeout, connection lost while sending, unrecognized response | `PluginError("push_uncertain", message, retryable=False)` |

The host never resends uncertain pushes automatically.

## Environment

| Variable | Meaning |
|---|---|
| `PUSHIKOO_URL` | Base URL of the host, e.g. `http://pushikoo:8000` |
| `PUSHIKOO_PLUGIN_URL` | Base URL of this plugin as seen by the host, e.g. `http://posts:8000` |
| `PUSHIKOO_JOIN_SECRET` | Registration secret shared with the host |
| `PUSHIKOO_DATA_DIR` | Data directory, default `/data`. Each plugin needs its own volume |

The plugin registers in the background and keeps trying while the host is unavailable. Every route, including `/health` and the UI, requires the session token.

A watchdog restarts a plugin that is stuck. When a call exceeds 1.5 times its time budget, the plugin rejects new calls with 503, waits up to 10 seconds for the others and exits. Run the container with `restart: unless-stopped`, and still set timeouts on upstream requests.

## Configuration

Assign Pydantic models before calling `create_app`:

```python
from typing import Annotated
from pydantic import BaseModel, Field

Secret = Annotated[str, Field(json_schema_extra={"writeOnly": True})]


class Config(BaseModel):
    accounts: dict[str, Secret] = Field(default_factory=dict)


class Instance(BaseModel):
    account: str = Field(
        title="Account",
        json_schema_extra={
            "x-i18n": {"zh": {"title": "账户"}, "ja": {"title": "アカウント"}}
        },
    )


Posts.config_model = Config
Posts.instance_config_model = Instance
Posts.default_timeout_seconds = 120
```

`config_model` applies to the whole plugin, `instance_config_model` to each instance. Both default to an empty object. The host renders forms from the generated JSON Schemas.

- `writeOnly` marks a string as secret. The UI never shows its value; the plugin receives it in `ctx.config`. Do not put credentials in defaults, descriptions or examples.
- `x-i18n` translates `title` and `description` in the UI. It works on fields and, through `ConfigDict(json_schema_extra=…)`, on models.

### Migration

`CONFIG_VERSION` (default 1) covers both models. Increase it with every incompatible change. When a plugin with a newer version registers, the host passes each stored configuration through `migrate_config` and saves the result if it is valid.

```python
class Example(Processer):
    CONFIG_VERSION = 2
    instance_config_model = Subscription

    def migrate_config(self, scope, from_version, config):
        result = config.copy()
        if scope == "instance" and from_version < 2 and "uid" in result:
            result.setdefault("user_id", result.pop("uid"))
        return result
```

`scope` is `"plugin"` or `"instance"`. The method returns the complete configuration and must handle every earlier version. It must be idempotent and must not access the network, files or shared state. The default implementation only fills in defaults. For a temporary failure raise a `PluginError` with `retryable=True`; any other failure asks the user to correct the configuration.

## Call context

| Attribute | Contents |
|---|---|
| `config`, `instance_config` | Validated model instances |
| `call_id`, `instance_id`, `deadline` | Identification and time limit of the call |
| `timezone` | IANA time zone for displayed times |
| `proxy` | Map from scheme to proxy URL, or `None` |
| `public_ui_url` | Public base URL of the plugin UI, or `None` |
| `files` | Files referenced by the input message, keyed by UUID |
| `host` | Host capabilities, e.g. `host.public_url_enabled` |
| `plugin_dir`, `instance_dir` | Persistent directories, created on first access |

`ctx.supports_protocol_minor(n)` checks for features without their own capability.

### Files

```python
uri = await ctx.upload("report.txt", b"hello", "text/plain")
message.body += f"\n\n[report]({uri})"

info = ctx.file(uri)  # mime, size, sha256, dimensions
content = await ctx.download(uri)
public = ctx.public_url(uri)  # signed link or None
```

Synchronous methods use `ctx.upload_sync` and `ctx.download_sync`. Only files referenced by the input message can be read.

Keep `pushikoo://files/<uuid>` in the body instead of internal or signed URLs. Public images can stay as `![alt](https://…)`; the host downloads them. Upload attachments and images that need a cookie or referrer. If the plugin fails to download an image that is public, leave the external address in the body so that the host tries.

## Errors

Raise `PluginError(code, message, retryable=…)`. The host retries only if `retryable` is true. Messages are shown to the user and must not contain credentials.

`ActionRequired(message, url)` asks for user interaction such as a login and raises an alert. It is retryable by default. `url` may be `None`.

| HTTP status | Cause |
|---|---|
| 400 | `PluginError` with `retryable=False` |
| 401 | Missing or invalid session token |
| 422 | Malformed request |
| 500 | Unhandled exception; returned without details, not retryable |
| 502 | `PluginError` with `retryable=True` |
| 503 | The watchdog is restarting the plugin |

An `HTTPException` with status 503 is converted to a non-retryable 502.

## Plugin UI

```python
from fastapi import APIRouter

pages = APIRouter()


@pages.get("/login")
async def login():
    return {"page": "login"}


Posts.ui = pages
```

The host serves `/ui/login` at `/plugins/<name>/ui/login` to signed-in users only; a signed-out browser is sent to the login page and back, so `action_url` can point there. Use relative links. WebSockets are not supported. `pushikoo_sdk.context.data_dir(request.app.state.data_root)` returns the same directory as `ctx.plugin_dir`.

## Logs

`create_app` configures logging with one JSON object per line: `timestamp`, `level`, `logger`, `message` and, during a call, `call_id`. Use the standard `logging` module.

- The plugin's package and the SDK log from INFO, other libraries from WARNING.
- `exc_info=True` logs exception types and code locations without messages. Unhandled exceptions are logged this way automatically.
- `message` is written as is. Do not log credentials, full URLs or configuration values.
- If the root logger already has handlers, the SDK leaves it alone.

## Markdown

Bodies use [`pushikoo-md-1`](https://github.com/Pushikoo/Pushikoo/blob/main/protocol/markdown.md), standard Markdown with no private conventions: a single line break is a soft break and renders as a space. `pushikoo_sdk.markdown` provides:

| Function | Purpose |
|---|---|
| `escape(text)` | Plain text to literal Markdown. A line break becomes a hard break, blank lines separate paragraphs; whitespace at line ends and repeated blank lines are dropped |
| `to_text(body)` | Plain text with image descriptions. Soft break → space, hard break → newline, blocks separated by a blank line |
| `split_images(body)` | The same text as an ordered list of `Text(text)` and `Image(src, alt)` |
| `parser()`, `walk(tokens)` | The protocol's parser and a token iterator, for plugins that render the body themselves |
| `serialize(tokens)` | Write parsed and edited tokens back as Markdown with the same meaning |
| `references(tokens, allowed)` | Check file references and image targets |

`parser(inspect=True)` keeps forbidden link targets visible for checking; never render its output. Layout of the final text (title, footer, line breaks of the target platform) is up to each pusher.

## Testing

`plugin_client` runs a plugin against an in-process fake host, including registration, authentication and file transfer:

```python
import pytest
from pushikoo_sdk.testing import plugin_client
from examples.getter import Example


@pytest.mark.asyncio
async def test_cold_fetch():
    async with plugin_client(Example()) as test:
        r = await test.call(
            "/getter/fetch", ids=["a"], context={"instance_config": {"greeting": "Hi"}}
        )
        assert r.json()["results"][0]["covers"] == ["a"]
        assert test.host.files
```

`test.host.add_file(data)` adds an input file, `test.host.info(key)` returns its entry for `context={"files": {key: …}}`, and `await test.migrate_config("instance", 1, {…})` runs a migration.

See [examples/](examples) for complete plugins.

## Image and release

```dockerfile
FROM ghcr.io/pushikoo/plugin-base:py3.12
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.13.8,source=/uv,target=/usr/local/bin/uv \
    uv export --frozen --no-dev --no-emit-project --format requirements-txt -o /tmp/requirements.txt && \
    pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt
COPY src/ src/
ARG PLUGIN_VERSION=0.0.0+local
RUN SETUPTOOLS_SCM_PRETEND_VERSION="$PLUGIN_VERSION" pip install --no-cache-dir --no-deps . && pip check
CMD ["uvicorn", "my_plugin.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

Dependencies are installed exactly as in `uv.lock`; the CI runs `uv sync --locked`, so the lock must be current. The base image contains the SDK with server dependencies. `py3.12-playwright` adds Playwright, Chromium and libzbar; do not install another Playwright version on top. On that base, add `--no-emit-package playwright` to `uv export`; otherwise the locked Playwright replaces the one that matches the installed browser and every launch fails. Exclude `.git`, `.env*`, virtual environments and private data in `.dockerignore`, and do not exclude `uv.lock`.

`.github/workflows/image.yml` in the plugin repository:

```yaml
name: Plugin image
on:
  push:
    branches: [main]
    tags: ['v*']
permissions:
  contents: write
  packages: write
jobs:
  image:
    uses: Pushikoo/pushikoo-sdk-python/.github/workflows/plugin-image.yml@v0.4.0
    with:
      fixture-file: test/fixture.json
```

The workflow builds the image and runs the [conformance checker](https://github.com/Pushikoo/Pushikoo/blob/main/protocol/README.md#conformance-checker) against it. For a `vX.Y.Z` tag it then publishes `ghcr.io/<owner>/<repository>:X.Y.Z` and creates a GitHub release. Pushes to `main` are only checked.

| Input | Meaning |
|---|---|
| `fixture-file` | Tracked JSON file with test input for the checker |
| `fixture` (secret) | The same as JSON text; cannot be combined with `fixture-file` |
| `test-compose` | Compose file with mock services. It must use the external network `pushikoo-test`; the plugin reaches the services by name |
| `allow-push` | Required for pushers, whose messages are really sent. Point them to a mock service |

## Development

```sh
uv sync --locked
uv run scripts/generate.py --check
uv run ruff check && uv run ruff format --check
uv run pytest -q
uv run python tests/markdown-tests/run.py
uv run scripts/conformance.py ../Pushikoo/protocol
```

To update the protocol, copy both YAML files and the Markdown test data from the main repository, set the commit in `protocol/REVISION`, `ci.yml` and `plugin-image.yml`, and run `uv run scripts/generate.py`.

A `vX.Y.Z` tag publishes the package to PyPI, rebuilds `ghcr.io/pushikoo/plugin-base:py3.12` and `:py3.12-playwright`, and creates a GitHub release.

## License

AGPL-3.0-only. See [NOTICE.md](NOTICE.md) for third-party test data.

# Pushikoo Python SDK

Python 3.12 · [HTTP 协议 1.1.0](https://github.com/Pushikoo/Pushikoo/tree/9dda19bb0617f8136e68fb3b0b9c7d2473c74cc6/protocol) · AGPL-3.0-only（[来源和测试数据许可](NOTICE.md)）

插件是独立 HTTP 服务，一份镜像、一个进程、一个角色。插件作者实现业务方法，不需要实现注册、鉴权或心跳。主程序可单独安装 Markdown 和协议模型，无需 FastAPI。

```bash
uv add 'pushikoo-sdk[server]==0.3.0'  # 插件；含 FastAPI、uvicorn、httpx
# 只需模型和 Markdown：pip install pushikoo-sdk==0.3.0
```

## 协议版本与可选特性

SDK 当前源码实现 HTTP 协议 **1.1.0**，可从 `pushikoo_sdk.PROTOCOL_VERSION` 读取。协议版本、宿主软件版本、插件包版本和配置版本相互独立。注册请求和响应的 `host` 能力表都必须带完整的 `protocol_version` 字符串，不再发送或接受仅有整数 `protocol` 的旧注册格式。请配套升级宿主与插件；换 workflow 引用不能替代升级运行时依赖。

- MAJOR：不兼容变更。注册只比较 MAJOR；不匹配时不建立会话，SDK 标记不兼容并每 5 分钟重试。
- MINOR：向后兼容的增量。相同 MAJOR 时，新旧 MINOR 均可注册。判断宿主特性时优先读对应能力字段；没有独立能力字段才按引入它的 MINOR 判断。
- PATCH：仅修订说明文字，不作为特性开关。

两份 OpenAPI 的 `info.version` 均为协议版本。注册不匹配时，HTTP 409 错误体中的 `protocol_version` 是宿主的版本。

在业务方法中，`ctx.host_protocol_version` 和 `ctx.host.protocol_version` 都是宿主声明的完整字符串；`ctx.host.host_version` 则是宿主软件版本。宿主重启或重新注册后，后续调用会看到新的能力表。

```python
# 假设协议 1.2.0 起支持某个增量特性；1.10.0 也满足，不比较字符串。
can_use_feature = ctx.supports_protocol_minor(2)
# 对于有明确能力字段的特性，不能假设高版本就开启了它。
can_share_files = ctx.host.public_url_enabled
```

## 三种入口

以下每段都是独立的 `main.py`，用 `uv run uvicorn main:app --host 0.0.0.0 --port 8000` 启动。每个方法都可以写 `def`（SDK 在线程池运行）或 `async def`。不同实例可能并发调用同一个插件对象；不要把当前配置放在 `self` 上。`name` 填稳定的分发包名，`version` 可以用 `importlib.metadata.version(name)` 读取。

### Getter

```python
from datetime import UTC, datetime
from pushikoo_sdk import Getter, Fetched, Message, create_app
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

`fetch` 可以先于 `list` 调用。`list` 返回有序且唯一的非空字符串 ID。`fetch` 返回以下对象的列表，合起来必须不重不漏地覆盖请求 ID：

- `Fetched(id='a', covers=['a', 'b'], message=msg)`：聚合时 `msg.source_id == 'a'`，不要再为 b 返回一项。
- `Gone(id='c')`：已删除或确实不存在，不能把列表缓存未命中当作删除。
- `FetchError(id='d', error=Error(code='busy', message='稍后重试', retryable=True))`：单项失败。

完整示例见 [examples/getter.py](examples/getter.py)。消息时间必须带时区；可选元数据 `title`、`author`（`Author(id=..., name=...)`）、`details`（仅展示的有序字符串）、`urls`、`extra`，正文 `body` 是 Markdown，不要重复写标题。

### Processer

```python
from pushikoo_sdk import Processer, Dropped, create_app
from pushikoo_sdk.markdown import map_text


class Filter(Processer):
    name = "pushikoo-example-processer"
    version = "0.1.0"

    def process(self, ctx, message):
        if message.body == "DROP":
            return Dropped(reason="命中过滤规则")
        message.body = map_text(message.body, lambda s: s.replace("A", "B"))
        return message


app = create_app(Filter())
```

### Pusher

```python
from pushikoo_sdk import Pusher, create_app
from pushikoo_sdk.markdown import format_message, to_text


class Console(Pusher):
    name = "pushikoo-example-pusher"
    version = "0.3.0"

    def push(self, ctx, message):
        text = to_text(format_message(message, timezone=ctx.timezone))
        print(text)  # 仅测试；实际投递成功后返回 None


app = create_app(Console())
```

SDK 不替 pusher 渲染或发送消息。插件在 `push(ctx, message)` 中自行调用 `format_message()`、`split_images()` 或 `to_text()`，完成实际 I/O，并在成功后返回 `None`。`POST /pusher/push` 的成功响应固定为 `{"result":"ok"}`。

pusher 必须按实际投递结果选择错误标记：

- 确定没有送达（连接没有建立、平台明确拒绝、发送前就失败）且稍后可能恢复：`PluginError(..., retryable=True)`。
- 请求可能已经交给平台但没有得到明确答复（读超时、发送途中断线、无法识别的响应、没有业务码的 HTTP 5xx）：`PluginError("push_uncertain", ..., retryable=False)`。主程序按不确定处理，绝不自动重发，由用户核实后重发或忽略。
- 明确拒绝且重试无用：`retryable=False`。

## 运行和配置

环境变量由 compose 注入，不要提交真实凭据：

| 名称 | 例子或含义 |
|---|---|
| `PUSHIKOO_URL` | `http://pushikoo:8000`，宿主内网根地址 |
| `PUSHIKOO_PLUGIN_URL` | `http://posts:8000`，宿主可达的本服务根地址 |
| `PUSHIKOO_JOIN_SECRET` | 与宿主共享的非空注册密钥，不是会话 token |
| `PUSHIKOO_DATA_DIR` | 可选，默认 `/data`；每个插件独占卷 |

启动时使用新 nonce，后台注册，宿主不可用时指数退避，协议不兼容等待 300 秒。每 15 秒报告当前调用；401 或宿主启动 ID 变化使会话失效并唤醒注册任务，不重放业务操作。所有路由（包括 `/health`、`/manifest` 和 UI）要求本次注册的 Bearer token。每个服务只运行一个 worker，配置 Docker `restart: unless-stopped`。到达调用时剩余预算的 1.5 倍仍未完成，看门狗开始拒绝新请求（503），等待其他未超期调用最多 10 秒后退出。插件仍应主动为上游请求设置超时。

用 Pydantic v2 定义配置，在创建应用**之前**把模型绑定到业务类：

```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field

Credential = Annotated[str, Field(json_schema_extra={"writeOnly": True})]


class Account(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "x-i18n": {
                "zh": {"title": "账户", "description": "服务账户登录信息"},
                "en": {"title": "Account", "description": "Service account login"},
                "ja": {
                    "title": "アカウント",
                    "description": "サービスアカウントのログイン情報",
                },
            }
        }
    )

    password: str = Field(
        title="Password",
        description="Service account password",
        json_schema_extra={
            "writeOnly": True,
            "x-i18n": {
                "zh": {"title": "密码", "description": "填写服务账户密码"},
                "en": {
                    "title": "Password",
                    "description": "Enter the service account password",
                },
                "ja": {
                    "title": "パスワード",
                    "description": "サービスアカウントのパスワードを入力",
                },
            },
        },
    )


class Config(BaseModel):
    accounts: dict[str, Account]
    tokens: dict[str, Credential] = Field(default_factory=dict)


class Instance(BaseModel):
    account: str


Posts.config_model = Config
Posts.instance_config_model = Instance
Posts.default_timeout_seconds = 120
```

省略任一模型时对应配置默认为空对象。SDK 从模型生成 JSON Schema；`writeOnly` 只标字符串或可空字符串，不要在任何层级的默认值、描述、示例或日志里放凭据。宿主隐藏管理端密钥，调用时 `ctx.config` 和 `ctx.instance_config` 是包含实际值的模型实例。

字段或模型可通过 `json_schema_extra` 添加协议 1.1.0 的 `x-i18n` 显示文案，如上例。每种语言只写非空的 `title` 和 `description`；界面按完整语言标签、主语言、原文逐字段回退。该注解不改变配置结构或校验，也不需要增加 `CONFIG_VERSION`。密钥字段必须把 `writeOnly` 与 `x-i18n` 保留在同一份最终 Schema 中；不要在译文里写入密钥值。

方法的 `ctx` 类型为 `pushikoo_sdk.context.CallContext[Config, Instance]`。可读 `ctx.call_id`、`ctx.instance_id`、`ctx.deadline`、`ctx.timezone`（主程序选择的 IANA 时区）、`ctx.proxy`（协议名到代理地址的字典或 None）、`ctx.public_ui_url`、`ctx.host`（能力表）、`ctx.files`。`ctx.plugin_dir` 是 `<根>/plugin`；`ctx.instance_dir` 是 `<根>/instances/<实例 ID 的 SHA-256>`，首次访问创建。迁移微博登录态时把 `.playwright/` 复制到插件级目录。页面可用 `pushikoo_sdk.context.data_dir(request.app.state.data_root, instance_id=None)` 取同一个目录。

### 配置版本和迁移

插件类声明 `CONFIG_VERSION`（默认 1，正整数）。manifest 的必填 `config_version` 同时覆盖插件级和实例级 Schema。**任一份配置有不兼容改动时，版本加 1**。宿主为每份配置保存其版本。插件注册时，对版本落后的配置，宿主逐份调用受会话保护的 `POST /config/migrate`；该接口不需要业务调用的 `context`。

- 输入：`{"scope":"instance","from_version":1,"config":{"uid":"42"}}`。`scope` 也可为 `"plugin"`，`config` 是含真实密钥的原始 JSON 对象。
- 输出：`{"config":{"user_id":"42","enabled":true}}`。迁移结果是完整替换，不会自动回填旧密钥；宿主复核当前 Schema 后才保存并更新版本。可重试失败先暂停相关调用，心跳或重新注册后重试；不可重试失败或校验失败才标为“配置需修正”。同版本和降级只校验，不反向迁移。
- 默认不重命名、不删字段，按 scope 选择当前 Pydantic 模型补齐缺省值。返回值必须通过模型与当前 Schema 校验。需要改结构时覆盖 `migrate_config`，同步、异步均可。旧密钥字段不再需要时，请在钩子里显式移除。钩子要能从任意受支持的旧版本直接迁移到当前版本，重复执行结果不变，且不访问网络、不写文件、不修改共享状态。

```python
from pydantic import BaseModel
from pushikoo_sdk import Processer, create_app


class Subscription(BaseModel):
    user_id: str
    enabled: bool = True


class Example(Processer):
    name = "pushikoo-example-subscription"
    version = "1.1.0"
    CONFIG_VERSION = 2
    instance_config_model = Subscription

    def migrate_config(self, scope, from_version, config):
        result = config.copy()
        if scope == "instance" and from_version < 2 and "uid" in result:
            result.setdefault("user_id", result.pop("uid"))
        return result

    def process(self, ctx, message):
        return message


app = create_app(Example())
```

钩子只返回配置字典，不要再包一层 `config`。输出不合法时 SDK 返回不可重试的错误；临时失败可显式抛 `PluginError("busy", "稍后重试", retryable=True)`。`retryable=false` 表示无法迁移，`true` 表示稍后再试。**不要在日志、异常消息或测试输出中包含密钥**。用测试辅助验证迁移时可调用 `await test.migrate_config("instance", 1, {"uid": "42"})`。

### 日志

`create_app` 会把插件容器的输出统一成每行一个 JSON，字段为 `timestamp`、`level`、`logger`、`message`；处理调用期间还带 `call_id`，与主程序日志、执行记录里的调用编号一致。插件照常使用标准库即可，不用自己配置：

```python
import logging

logger = logging.getLogger(__name__)
logger.info("已读取 %d 条", 3)
```

- 插件自己的包和 SDK 从 INFO 开始输出，第三方库只输出 WARNING 以上，因为它们的普通日志可能带有含令牌的完整 URL。
- 用 `exc_info=True` 记录异常时只输出异常类型和代码位置，不输出异常消息。未处理的异常由 SDK 自动这样记录。
- `message` 会原样输出，不要写入密钥、完整 URL 或配置值。
- 创建应用前已经自行配置过根日志的，SDK 不再改动。

### 错误和页面

从 SDK 0.1.5 起，插件协议的 HTTP 状态码仅辅助诊断。**错误类型以错误体的 `code` 为准，只有 `retryable: true` 才允许宿主按策略重试**，不能只凭 5xx 判断是否重试。

| HTTP | SDK 返回条件 |
|---|---|
| 503 | 仅看门狗进入 drain：`/health` 和新调用返回 `code: draining` |
| 502 | 可重试的业务或上游错误：`PluginError(..., retryable=True)`（包括默认 `retryable=True` 的 `ActionRequired`），不影响插件健康状态 |
| 400 | 不可重试的 `PluginError`，如配置、业务参数错误或 `ActionRequired(..., retryable=False)` |
| 401 | 缺少或无效的会话凭据，鉴权先于 drain 检查 |

业务错误请抛 `PluginError`，而不是透传上游 HTTP 状态码。直接抛 `HTTPException(503)` 会被 SDK 转为 502，但仍是 `http_error`、`retryable: false`。请求体结构校验失败仍返回 422。Getter 的部分失败仍以 HTTP 200 返回逐 ID 的 `FetchError`。

```python
from fastapi import APIRouter
from pushikoo_sdk import ActionRequired, PluginError

pages = APIRouter()


@pages.get("/login")
async def login():
    return {"page": "登录"}


Posts.ui = pages  # 在 create_app 前；路径会自动加 /ui

# 在业务方法内按需抛出：
# raise ActionRequired('登录过期', ctx.public_ui_url + 'login' if ctx.public_ui_url else None)
# raise PluginError('rate_limited', '上游限流', retryable=True)
```

`ActionRequired` 的 `retryable` 默认为 `True`，表示用户完成页面提示的操作后可以重试；不可重试时显式传入 `retryable=False`。`action_required` 无 URL 也能告警。主程序反代 `/plugins/{name}/ui/login` 到 `/ui/login`；例如 `X-Forwarded-Prefix: /plugins/demo` 会设置 ASGI `root_path`。页面用相对链接，不使用 WebSocket。错误消息会给用户看，请勿附带密钥。意外异常统一返回无异常详情的 500，不默认重试；推送超时等无法确认是否送达的情况必须使用 `push_uncertain`，不要自行盲重发。

### 文件

```python
uri = await ctx.upload("report.txt", b"hello", "text/plain")
message.body += f"\n\n[附件]({uri})"
# 下游从消息取得 URI 后：
info = ctx.file(uri)  # FileInfo，含 mime、size、sha256 等
content = await ctx.download(uri)  # 校验内网地址、长度和摘要
internal = ctx.internal_url(uri)
public = ctx.public_url(uri)  # 可能是 None；绝不能向公网转发会话 token
```

同步业务方法使用 `ctx.upload_sync(...)`、`ctx.download_sync(uri)`。下游只能解析输入 `ctx.files` 中的引用，按 UUID 索引。正文中保留 `pushikoo://files/<uuid>`；不要写入内网或短期公网地址。公开图片可直接写 `![说明](https://...)`；需要 cookie、Referer 的图片和所有附件先上传。SDK 不自动下载外站图片。

### Markdown

从 `pushikoo_sdk.markdown` 导入：

- `escape(text)` 转义原始文字，并把每个原始换行编码为字面换行，以便连续空行和带空格的空行逐字往返；`escape_preserving_lines(text)` 是强调这一用途的兼容别名。`map_text(body, fn)` 对每个解码后的文字节点调用函数，自动转义写回。会处理链接标签，跳过目标、图片和代码。不要在回调里再次转义。
- `to_text(body)` 取纯文字（含图片说明），段落之间保留一个空行、硬换行和结尾换行原样保留、`hr` 输出 `---`；`split_images(body)` 按顺序返回 `Text(text)` 和 `Image(src, alt)`，保留重复图片。
- `to_html(body, resolve=...)` 将原始 HTML 作为文字，检查目标协议。可选回调把文件 URI 换成邮件 `cid:` 等地址。
- `format_message(message, timezone=...)` 按旧 Template.v1 顺序拼接：可选标题、正文及原图顺序、作者/`%H:%M` 本地时间/非空 `details`（以 ` · ` 连接）、逐行裸原文链接；例如 `format_message(message, header=lambda m: '', footer=lambda m: '完')` 可覆盖 Markdown 头尾。pusher 默认传入 `ctx.timezone`。
- 宿主复用 P1 的 `parser(inspect=True)`、`walk`、`references`、`rewrite`、`serialize`、`format_once(source, download=..., allowed=..., strict=False)`。下载回调同步返回 UUID 或 None；可先异步收集下载结果再查表。宽松解析器只用于检查目标，不能输出 HTML。授权、网络安全、告警、最终引用复查属于宿主。

## 测试

`plugin_client` 在进程内启动假宿主和插件，走注册、鉴权、文件 HTTP 路径，不访问真实宿主。使用 pytest-asyncio：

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
        assert (await test.client.get("/health")).status_code == 200
```

`test.host.add_file(b'data')` 返回 UUID，`test.host.info(key)` 构造 `context={'files': {key: ...}}` 的值。假宿主只供测试；实际插件仍需跑协议一致性检查。

## 镜像与自动发布

插件仓库的 `Dockerfile`（换成自己的包路径；Playwright 插件换 `py3.12-playwright`，预装 Chromium 和 libzbar）：

```dockerfile
FROM ghcr.io/pushikoo/plugin-base:py3.12
COPY . .
ARG PLUGIN_VERSION=0.0.0+local
RUN SETUPTOOLS_SCM_PRETEND_VERSION="$PLUGIN_VERSION" pip install --no-cache-dir .
CMD ["uvicorn", "my_plugin.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

基础镜像包含 SDK、服务依赖和 pip，工作目录 `/plugin`。插件包声明兼容版本 `pushikoo-sdk[server]>=0.3,<0.4`；不要覆盖镜像内 Playwright 版本。用 `.dockerignore` 排除 `.git`、`.env*`、`.venv`、私有测试配置、数据和登录态。

插件仓库的 `.github/workflows/image.yml`：

```yaml
name: Plugin image
on:
  push:
    branches: [rewrite]
    tags: ['v*']
permissions:
  contents: read
  packages: write
jobs:
  image:
    uses: Pushikoo/pushikoo-sdk-python/.github/workflows/plugin-image.yml@v0.3.0
    with:
      allow-push: true
      test-compose: ci/compose.yaml
      fixture-file: ci/fixtures/dingtalk.json
    # 或省略 fixture-file，传入生成的私有 JSON：
    # secrets:
    #   fixture: ${{ secrets.CONFORMANCE_FIXTURE }}
```

`test-compose` 是可选的仓库相对 Compose 文件路径。workflow 先创建一个全新的 `pushikoo-test` 网络，再运行 `docker compose -f <文件> up -d --wait`，然后才启动插件和 checker；Compose 中的 mock 服务可从插件通过服务名访问。Compose 文件要声明 `networks: {default: {name: pushikoo-test, external: true}}`。退出时（包括一致性失败）执行 `docker compose ... down -v` 并删除网络。fixture 文件路径必须是仓库中已跟踪的相对路径，会复制到 runner 私有临时目录并以只读方式挂载到 checker；`fixture-file` 与 `fixture` secret 互斥，同时使用会在创建网络前失败。两项 input 都留空时不启动 Compose，也不向 checker 传 fixture；pusher 要通过 mock 投递仍需 `allow-push: true`。

`fixture-file` 是仓库内已跟踪的相对 JSON 文件路径。workflow 会复制到私有临时目录并以只读方式挂给 checker；不会把整个 workspace 挂入容器。`fixture-file` 和 `fixture` secret 互斥，同时设置会失败。文件适合非敏感、固定的可复现用例；secret 适合生成或私有配置。secret 示例：`{"config":{},"instance_config":{},"ids":["cold-id"]}`。密钥只用测试值。工具必须实际成功调用该角色；空时间线要给出样例 ID，真实 pusher 要显式授权。构建并运行一致性工具后才会推送。仅 `rewrite` 分支和 `v*` 标签的 push 发布，`publish: false` 可禁用。`rewrite` 推送同一镜像的 `:sha-<提交前 7 位>` 和 `:rewrite` 两个标签，构建参数 `PLUGIN_VERSION` 为 `0.0.0+rewrite.g<提交前 7 位>`。`v1.2.3` 对应 `ghcr.io/<调用方组织小写>/<仓库名小写>:1.2.3`，适用于 Pushikoo 和 EvATive7Cloud；首次发布后按需在包设置中改为公开。

首次推送 GHCR 时偶尔会在镜像层上传后返回 `denied`，只留下没有 tag 的子清单。从 workflow v0.1.2 起，失败时分别等待 5、15、30 秒重推同一本地镜像，不重新调用插件或重复投递。仍失败则任务报错。先查 job 日志是否有 `Packages: write`、包的 Manage Actions access 是否允许调用仓库写入以及源仓库是否关联正确。使用旧版本时可重跑失败的 image job。不要因为一次瞬时错误扩大组织权限。

一致性工具会对两个 scope 的当前配置各调用两次 `/config/migrate`，校验输出 Schema 和幂等性。可在 fixture 的 `migrations` 数组中加旧版用例，每项含 `scope`、`from_version`、`config` 和可选的完整预期值 `expected`。参考 [示例 Getter](examples/getter.py) 和 [测试数据](examples/fixture.json)：插件级补默认值，实例级将 `salutation` 改名为 `greeting`。只提交虚构的测试数据。

## SDK 维护

```bash
uv sync --locked
uv run scripts/generate.py --check
uv run ruff check && uv run ruff format --check
uv run pytest -q
uv run python tests/markdown-tests/run.py
uv run scripts/conformance.py /path/to/Pushikoo/protocol
uv build
docker build --target standard --build-arg SDK_VERSION=0.3.0 -t plugin-base:py3.12 .
docker build --target playwright --build-arg SDK_VERSION=0.3.0 -t plugin-base:py3.12-playwright .
```

协议来源见 `protocol/REVISION`。升级时同步两个 YAML、测试 JSON、两个 workflow 中固定的上游提交和来源说明，运行 `uv run scripts/generate.py` 并复查差异。生成器只处理当前协议的 OpenAPI 子集。CI 对照固定上游逐文件比较，使用独立锁文件运行官方一致性工具。发布 `vX.Y.Z` tag 后 `package.yml` 用 hatch-vcs 生成版本，PyPI Trusted Publishing（无 environment）与两个 GHCR 基础镜像独立发布。

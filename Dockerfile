FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv
WORKDIR /sdk
COPY pyproject.toml uv.lock README.md LICENSE NOTICE.md ./
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy
RUN uv sync --locked --no-dev --extra server --no-install-project && uv pip install --python /opt/venv/bin/python pip
COPY src/ src/
ARG SDK_VERSION=0.0.0+local
RUN SETUPTOOLS_SCM_PRETEND_VERSION="${SDK_VERSION}" uv build --wheel

FROM python:3.12-slim AS runtime
LABEL org.opencontainers.image.source="https://github.com/Pushikoo/pushikoo-sdk-python"
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /plugin
COPY --from=build /opt/venv /opt/venv

FROM runtime AS browser
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# Playwright's bundled Node needs libatomic even to run install-deps.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 libzbar0 && \
    pip install --no-cache-dir playwright==1.66.1 && playwright install --with-deps chromium && \
    rm -rf /var/lib/apt/lists/*

FROM browser AS playwright
RUN --mount=from=build,source=/sdk/dist,target=/wheels pip install --no-index /wheels/*.whl && pip check

FROM runtime AS standard
RUN --mount=from=build,source=/sdk/dist,target=/wheels pip install --no-index /wheels/*.whl && pip check

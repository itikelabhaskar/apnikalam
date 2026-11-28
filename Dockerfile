ARG TEST_TOOLS_BASE=dependencies
FROM python:3.11.14-slim-bookworm@sha256:65a93d69fa75478d554f4ad27c85c1e69fa184956261b4301ebaf6dbb0a3543d AS dependencies
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends espeak-ng libgomp1 ca-certificates && rm -rf /var/lib/apt/lists/*
COPY requirements.lock .
RUN --mount=type=cache,target=/root/.cache/pip pip install --index-url https://pypi.org/simple -r requirements.lock
RUN mkdir /data /models && useradd -u 10001 -m kalam && chown -R kalam:kalam /data /models

FROM dependencies AS unit-test
COPY requirements-test.lock .
RUN --mount=type=cache,target=/root/.cache/pip pip install --index-url https://pypi.org/simple -r requirements-test.lock
COPY server server
COPY web web
COPY tests tests
COPY training training
COPY pytest.ini .
USER kalam

FROM dependencies AS runtime
COPY server server
COPY web web
USER kalam
EXPOSE 8000
FROM ${TEST_TOOLS_BASE} AS test-tools
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
COPY requirements-test.lock .
RUN --mount=type=cache,target=/root/.cache/pip pip install --index-url https://pypi.org/simple -r requirements-test.lock && if [ ! -d /opt/playwright/chromium_headless_shell-1194 ]; then playwright install --with-deps --only-shell chromium; fi

FROM test-tools AS test
COPY server server
COPY web web
COPY tests tests
COPY pytest.ini .
USER kalam

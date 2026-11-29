# syntax=docker/dockerfile:1
ARG PYTHON_IMAGE=python:3.12.16-slim-trixie

# Install runtime dependencies into a separate prefix
FROM ${PYTHON_IMAGE} AS deps
WORKDIR /build
COPY requirements.txt .
# Shared package, passed in with --build-context common=services/common.
# hadolint ignore=DL3022
COPY --from=common . /tmp/common
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /tmp/common

# Lint and unit tests; CI builds this target and fails on errors
FROM ${PYTHON_IMAGE} AS test
WORKDIR /src
COPY requirements.txt requirements-dev.txt ./
# hadolint ignore=DL3022
COPY --from=common . /tmp/common
RUN pip install --no-cache-dir -r requirements-dev.txt /tmp/common
COPY pyproject.toml ./
COPY app/ app/
COPY tests/ tests/
RUN ruff check . && pytest -q

# Runtime image: no build tools, non-root
FROM ${PYTHON_IMAGE} AS runtime
ARG APP_VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_VERSION=${APP_VERSION}
# Apply Debian security fixes released after the base image was built.
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*
COPY --from=deps /install /usr/local
WORKDIR /app
COPY app/ app/
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin waldo
USER 10001
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=3s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=2)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]

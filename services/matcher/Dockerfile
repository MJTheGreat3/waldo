# syntax=docker/dockerfile:1
ARG PYTHON_IMAGE=python:3.12.16-slim-trixie

# The model weights, fetched once at a pinned revision and checked against a
# pinned sha256 (the same value as model/manifest.json, which the matcher
# checks again at startup). They get their own layer, so a code change
# reuses it and a model change replaces only it (ADR-002).
FROM scratch AS model
ADD --chmod=644 --checksum=sha256:f22797eabf810a75e41de68d378541ebea372122b25c4ce3ef25ff618250c20a \
    https://huggingface.co/onnx-community/dinov2-small/resolve/8b1f705a3a7f6f062f6bdd21986c1583d3ef105d/onnx/model.onnx \
    /model/model.onnx
COPY model/manifest.json /model/manifest.json

# The same model quantized to int8 (version 1.1.0, ADR-011): a quarter of the size and about
# twice as fast on one core, at the same scores on the evaluation set. It ships beside the
# fp32 model in its own layer; a pod serves it only when MODEL_DIR points at it (the canary).
FROM scratch AS model-int8
ADD --chmod=644 --checksum=sha256:c179f8f7f592449c4c1bca4cd124a7538021428c5ffb89afde9503935b197efb \
    https://huggingface.co/onnx-community/dinov2-small/resolve/8b1f705a3a7f6f062f6bdd21986c1583d3ef105d/onnx/model_quantized.onnx \
    /model/model.onnx
COPY model/int8/manifest.json /model/manifest.json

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
COPY --from=model /model /models/dinov2-small
COPY --from=model-int8 /model /models/dinov2-small-int8
COPY pyproject.toml ./
COPY app/ app/
COPY eval/ eval/
COPY tests/ tests/
# The model gate (ADR-007): every model the image ships must still match the labelled pairs
# as well as eval/gate.json asks. It prints the scores, so the build log shows them.
RUN ruff check . && pytest -q \
 && python -m eval.evaluate --gate eval/gate.json \
 && python -m eval.evaluate --model-dir /models/dinov2-small-int8 --gate eval/gate.json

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
COPY --from=model /model /models/dinov2-small
COPY --from=model-int8 /model /models/dinov2-small-int8
WORKDIR /app
COPY app/ app/
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin waldo
USER 10001
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=3s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=2)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]

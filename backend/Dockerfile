# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System libraries needed by pyproj/shapely/numpy wheels are bundled in the
# wheels; only the runtime helpers (curl for the health check) are installed.
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*

FROM base AS dependencies
COPY requirements.txt requirements-dev.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

FROM dependencies AS runtime
RUN useradd --create-home --shell /bin/bash terramap \
 && mkdir -p /data \
 && chown terramap:terramap /data
COPY --chown=terramap:terramap . /app
USER terramap
ENV TERRAMAP_STORAGE_ROOT=/data
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=5 \
  CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
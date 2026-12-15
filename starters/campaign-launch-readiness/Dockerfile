# syntax=docker/dockerfile:1@sha256:87999aa3d42bdc6bea60565083ee17e86d1f3339802f543c0d03998580f9cb89

FROM ghcr.io/astral-sh/uv:0.11.28@sha256:0f36cb9361a3346885ca3677e3767016687b5a170c1a6b88465ec14aefec90aa AS uv

FROM python:3.12.11-slim@sha256:47ae396f09c1303b8653019811a8498470603d7ffefc29cb07c88f1f8cb3d19f AS builder

WORKDIR /build
COPY --from=uv /uv /uvx /bin/
COPY starters/campaign-launch-readiness/pyproject.toml starters/campaign-launch-readiness/uv.lock ./
RUN uv export \
        --locked \
        --no-dev \
        --no-emit-project \
        --format requirements.txt \
        --output-file requirements.lock && \
    python -m pip wheel \
        --require-hashes \
        --only-binary=:all: \
        --wheel-dir /wheels \
        --requirement requirements.lock

FROM python:3.12.11-slim@sha256:47ae396f09c1303b8653019811a8498470603d7ffefc29cb07c88f1f8cb3d19f

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app
RUN --mount=type=bind,from=builder,source=/wheels,target=/wheels \
    --mount=type=bind,from=builder,source=/build/requirements.lock,target=/tmp/requirements.lock \
    python -m pip install \
        --no-cache-dir --no-index --find-links=/wheels \
        --require-hashes --requirement /tmp/requirements.lock && \
    useradd --uid 10001 --create-home astraform

COPY starters/campaign-launch-readiness/LICENSE starters/campaign-launch-readiness/NOTICE /usr/share/licenses/campaign-launch-readiness/
USER 10001
CMD ["python", "--version"]

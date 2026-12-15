# syntax=docker/dockerfile:1@sha256:87999aa3d42bdc6bea60565083ee17e86d1f3339802f543c0d03998580f9cb89

FROM ghcr.io/astral-sh/uv:0.11.28@sha256:0f36cb9361a3346885ca3677e3767016687b5a170c1a6b88465ec14aefec90aa AS uv

FROM python:3.12.11-slim@sha256:47ae396f09c1303b8653019811a8498470603d7ffefc29cb07c88f1f8cb3d19f AS builder

WORKDIR /build

COPY --from=uv /uv /uvx /bin/
COPY providers/credit-card-payment-advice/python-fastapi-banking/pyproject.toml providers/credit-card-payment-advice/python-fastapi-banking/uv.lock providers/credit-card-payment-advice/python-fastapi-banking/README.md \
     providers/credit-card-payment-advice/python-fastapi-banking/LICENSE providers/credit-card-payment-advice/python-fastapi-banking/NOTICE ./python-fastapi-banking/
COPY providers/credit-card-payment-advice/python-fastapi-banking/src ./python-fastapi-banking/src

RUN uv export \
        --locked \
        --no-dev \
        --group build \
        --no-emit-project \
        --format requirements.txt \
        --output-file /build/requirements.lock \
        --directory /build/python-fastapi-banking && \
    python -m pip wheel \
        --require-hashes \
        --only-binary=:all: \
        --wheel-dir /wheels \
        --requirement /build/requirements.lock && \
    python -m pip install \
        --no-cache-dir \
        --no-index \
        --find-links=/wheels \
        setuptools==83.0.0 \
        wheel==0.47.0 && \
    python -m pip wheel \
        --no-index \
        --no-deps \
        --no-build-isolation \
        --wheel-dir /wheels \
        ./python-fastapi-banking


FROM python:3.12.11-slim@sha256:47ae396f09c1303b8653019811a8498470603d7ffefc29cb07c88f1f8cb3d19f

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN --mount=type=bind,from=builder,source=/wheels,target=/wheels \
    python -m pip install --no-cache-dir --no-index --find-links=/wheels \
        /wheels/banking_remote_domain_python-*.whl

COPY providers/credit-card-payment-advice/python-fastapi-banking/LICENSE providers/credit-card-payment-advice/python-fastapi-banking/NOTICE /usr/share/licenses/astraform-python-banking/

EXPOSE 8092

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8092/actuator/health', timeout=3).read()" || exit 1

CMD ["uvicorn", "banking_remote_domain_python.main:app", "--host", "0.0.0.0", "--port", "8092"]

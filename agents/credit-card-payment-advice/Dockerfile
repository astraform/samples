# syntax=docker/dockerfile:1@sha256:87999aa3d42bdc6bea60565083ee17e86d1f3339802f543c0d03998580f9cb89

FROM ghcr.io/astral-sh/uv:0.11.28@sha256:0f36cb9361a3346885ca3677e3767016687b5a170c1a6b88465ec14aefec90aa AS uv

FROM python:3.12.11-slim@sha256:47ae396f09c1303b8653019811a8498470603d7ffefc29cb07c88f1f8cb3d19f AS builder

WORKDIR /build
COPY --from=uv /uv /uvx /bin/
COPY --chmod=0644 agents/credit-card-payment-advice/pyproject.toml agents/credit-card-payment-advice/uv.lock ./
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
ENV BANKING_ADVICE_AGENT_URL=http://localhost:8099

WORKDIR /app
RUN --mount=type=bind,from=builder,source=/wheels,target=/wheels \
    --mount=type=bind,from=builder,source=/build/requirements.lock,target=/tmp/requirements.lock \
    python -m pip install \
        --no-cache-dir --no-index --find-links=/wheels \
        --require-hashes --requirement /tmp/requirements.lock && \
    useradd --uid 10001 --create-home astraform

COPY --chmod=0644 agents/credit-card-payment-advice/app.py ./
COPY --chmod=0644 agents/credit-card-payment-advice/input.schema.json agents/credit-card-payment-advice/bank-backend.input.schema.json agents/credit-card-payment-advice/output.schema.json ./
COPY --chmod=0644 starters/credit-card-payment-advice/run-customer.py starters/credit-card-payment-advice/customer-run-evidence.py \
    starters/credit-card-payment-advice/customers.py starters/credit-card-payment-advice/scenario.json ./

COPY --chmod=0644 agents/credit-card-payment-advice/LICENSE agents/credit-card-payment-advice/NOTICE /usr/share/licenses/astraform-banking-advice/

USER 10001
EXPOSE 8099
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8099/health', timeout=3).read()" || exit 1

CMD ["uvicorn", "app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8099"]

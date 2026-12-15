#!/usr/bin/env bash
# Check the same image at build time and by digest before promotion.
set -euo pipefail

image="${1:?image name is required}"
ref="${2:?image tag or digest is required}"
container=""
cleanup() {
  if [[ -n "$container" ]]; then
    docker rm -f "$container" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

case "$image" in
  samples-banking-starter-advice|samples-monthly-statement-review-advice)
    container="$(docker run -d --network none \
      -e BANKING_BACKEND_URL=http://127.0.0.1:1 \
      -e BANKING_LLM_BASE_URL=http://127.0.0.1:1/v1 \
      -e BANKING_LLM_AUTH_TYPE=none \
      -e BANKING_LLM_MODEL=ci-startup-only \
      -e BANKING_LLM_BINDING_REVISION=ci-startup-only \
      "$ref")"
    deadline=$((SECONDS + 60))
    until docker exec "$container" python -c \
        "import urllib.request; from astraform_platform_client import ApiClient; urllib.request.urlopen('http://127.0.0.1:8099/health', timeout=3).read()"; do
      if (( SECONDS >= deadline )); then
        docker logs "$container" >&2 || true
        exit 1
      fi
      sleep 2
    done
    docker exec "$container" python /app/run-customer.py --help >/dev/null
    ;;
  samples-marketing-ops-creative-agency)
    container="$(docker run -d -e CREATIVE_AGENCY_GENERATION_MODE=deterministic \
      -p 127.0.0.1:8091:8091 "$ref")"
    deadline=$((SECONDS + 120))
    until curl -fsS --connect-timeout 2 --max-time 5 \
        http://127.0.0.1:8091/actuator/health/readiness >/dev/null; do
      if (( SECONDS >= deadline )); then
        docker logs "$container" >&2 || true
        exit 1
      fi
      sleep 2
    done
    CREATIVE_AGENCY_A2A_URL=http://127.0.0.1:8091 \
      bash starters/campaign-launch-readiness/check-creative-agency-a2a-v1-live.sh
    ;;
  samples-retail-returns-tools)
    docker run --rm --network none "$ref" python -c 'import a2a, uvicorn; from astraform_platform_client import ApiClient'
    ;;
  samples-campaign-launch-readiness-tools)
    docker run --rm --network none "$ref" python -c 'from astraform_platform_client import ApiClient'
    ;;
  samples-java-spring-banking|samples-monthly-statement-review-bank|samples-banking-starter-bank|samples-marketing-ops-remote)
    container="$(docker run -d --network none "$ref")"
    deadline=$((SECONDS + 180))
    until [[ "$(docker inspect --format '{{.State.Health.Status}}' "$container")" == healthy ]]; do
      if (( SECONDS >= deadline )) || [[ "$(docker inspect --format '{{.State.Running}}' "$container")" != true ]]; then
        docker logs "$container" >&2 || true
        exit 1
      fi
      sleep 2
    done
    ;;
  *)
    echo "Unexpected image name: $image" >&2
    exit 1
    ;;
esac

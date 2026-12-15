#!/usr/bin/env bash
# Verify one module. Only image-producing modules supply an image name.
set -euo pipefail
cd "${1:?module directory required}"
log=$(mktemp)
trap 'rm -f "$log"' EXIT

goals=(verify)
for delay in 30 60 0; do
  if mvn -B -ntp -Dstyle.color=never "${goals[@]}" 2>&1 | tee "$log"; then
    break
  else
    status=$?
  fi
  if (( delay == 0 )) || ! grep -Eiq '^\[(ERROR|FATAL)\].*(could not|failed to) transfer (artifact|metadata).*https://repo\.maven\.apache\.org/maven2[)/:].*(http status|status code):? *429([^0-9]|$)' "$log"; then
    exit "$status"
  fi
  echo "Maven Central rate limited a dependency transfer. Retrying in ${delay}s."
  sleep "$delay"
  # Recheck failed downloads even if Resolver cached the previous failure.
  goals=(-U verify)
done

if [[ -n "${2:-}" ]]; then
  jars=(target/*.jar)
  if [[ ${#jars[@]} != 1 || ! -f "${jars[0]}" || ! -s "${jars[0]}" || -L "${jars[0]}" ]]; then
    echo "Expected one packaged application JAR for $2" >&2
    exit 1
  fi
  # Match the /tmp/app.jar output of the Dockerfile's Maven stage.
  destination="${RUNNER_TEMP:?}/java-images/$2/tmp"
  mkdir -p "$destination"
  cp "${jars[0]}" "$destination/app.jar"
fi

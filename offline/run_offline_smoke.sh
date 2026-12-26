#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONTAINER="drw-offline"

cleanup() {
  docker rm -f "${CONTAINER}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

sha256sum -c SHA256SUMS
docker load -i drawing-review-offline.tar
docker rm -f "${CONTAINER}" >/dev/null 2>&1 || true
docker run -d --name "${CONTAINER}" --network none --read-only --tmpfs /tmp drawing-review:offline

ready=0
for _ in $(seq 1 30); do
  if docker exec "${CONTAINER}" python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/readyz', timeout=2)" \
    >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if [ "${ready}" -ne 1 ]; then
  echo "container did not become ready on /readyz" >&2
  docker logs "${CONTAINER}" >&2 || true
  exit 1
fi

docker exec -i "${CONTAINER}" sh -c 'cat > /tmp/expected-syn-001.json' < expected-syn-001.json
docker exec -i "${CONTAINER}" python - < "${SCRIPT_DIR}/offline_client.py"
# /app is read-only (--read-only); keep the lineage records on the /tmp tmpfs.
docker exec "${CONTAINER}" drawing-review eval --data /app/golden --report /tmp/eval.md --runs-dir /tmp/runs
docker exec "${CONTAINER}" python -c "
import socket, sys
s = socket.socket()
s.settimeout(2)
try:
    s.connect(('1.1.1.1', 443))
    sys.exit('network reachable: FAIL')
except OSError:
    print('no outbound network: OK')
"

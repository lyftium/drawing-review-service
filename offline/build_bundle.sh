#!/usr/bin/env bash
set -euo pipefail

mkdir -p dist/offline
docker save drawing-review:offline -o dist/offline/drawing-review-offline.tar
cp offline/requirements.hashed.lock offline/base-image.lock dist/offline/
cp golden/expected/syn-001.json dist/offline/expected-syn-001.json
(
  cd dist/offline
  find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
)
tar -C dist -czf dist/drawing-review-offline-bundle.tgz offline

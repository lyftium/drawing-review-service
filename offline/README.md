# Offline bundle & no-network runtime smoke

This directory packages `drawing-review-service` so it can be built from a local
wheelhouse and run with networking disabled (`docker run --network none`).

## What this test proves

- Dependency resolution is hash-pinned (`offline/requirements.hashed.lock`,
  matching every version in `requirements.lock`) and the base image is pinned by
  digest (`offline/base-image.lock`).
- `Dockerfile.offline` installs packages strictly from the local wheelhouse with
  `--no-index --require-hashes --no-deps` and builds with `docker build --network none`.
- At runtime (`offline/run_offline_smoke.sh`), the container starts with
  `--network none --read-only --tmpfs /tmp`, serves `/readyz` and `/v1/analyze`
  on loopback (`127.0.0.1:8080`), reproduces the golden `document_id` and
  `summary` on synthetic drawing `syn-001.png`, runs `drawing-review eval`
  against `/app/golden`, and confirms outbound sockets fail.
- Every artifact in the transferred bundle is checked with `sha256sum -c SHA256SUMS`.

## What this test does NOT prove

- It proves **no network at runtime in this test**, not a formal security audit
  or "certified air-gapped" accreditation.
- It exercises the default CPU `stub` detector, `stub` OCR, and `rules`
  interpreter backends on synthetic golden drawings — not the optional YOLO,
  Tesseract, remote LLaVA, or GPU (`Dockerfile.gpu`) paths.
- It records SHA-256 checksums, not cryptographic artifact signing (Cosign /
  Sigstore) or SBOM attestation.

## Workflow

1. **Connected host (build wheelhouse, image, and tarball):**

   ```sh
   mkdir -p dist/offline/wheelhouse
   pip download --require-hashes -r offline/requirements.hashed.lock \
     --only-binary=:all: -d dist/offline/wheelhouse
   pip wheel --no-deps . -w dist/offline/wheelhouse

   BASE=$(cat offline/base-image.lock)
   docker pull "$BASE"
   cp -r dist/offline/wheelhouse ./wheelhouse
   docker build --network none -f Dockerfile.offline \
     --build-arg BASE="$BASE" --build-arg GIT_SHA="$(git rev-parse HEAD)" \
     -t drawing-review:offline .
   bash offline/build_bundle.sh
   ```

2. **Restricted / offline host (verify checksums and run smoke):**

   ```sh
   tar -xzf drawing-review-offline-bundle.tgz
   cd offline
   bash /path/to/repo/offline/verify_bundle.sh
   bash /path/to/repo/offline/run_offline_smoke.sh
   ```

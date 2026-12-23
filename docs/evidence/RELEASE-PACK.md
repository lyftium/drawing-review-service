# Release evidence pack

What is **implemented** and **recorded in this repository**, with the boundary of each result.

| Artefact | Path | Evidence | Boundary |
|---|---|---|---|
| CPU tests | [`laptop-smoke-2026-11-04.md`](laptop-smoke-2026-11-04.md) and CI | Service contracts, stubs, and evaluation harness | No GPU or real-model quality |
| Golden evaluation | `make eval` | Synthetic golden-set gates run | Synthetic drawings only |
| Tesseract OCR | [`reports/eval-tesseract.md`](../../reports/eval-tesseract.md) | Tesseract 5.3.4 on the same 12 synthetic drawings | Stub localization; not YOLO or LLaVA |
| YOLO detector | [`reports/eval-yolo-heldout.md`](../../reports/eval-yolo-heldout.md) | Held-out detection on the same 12 synthetic drawings after generator training | Synthetic sheets only; detection-recall gate Fail; not a production score |
| Manifest schema | [`kubeconform-2026-11-04.md`](kubeconform-2026-11-04.md) | Kubernetes and optional serving overlays validate | Not a live cluster apply |
| Kind deployment | [`kind-smoke-2026-11-04.md`](kind-smoke-2026-11-04.md) and [`kind-apply/`](kind-apply/) | Local readiness, evaluation completion, and rollback | CPU stubs; local cluster |
| Model/data/risk records | [`../model-card.md`](../model-card.md), [`../data-card.md`](../data-card.md), [`../risk-register.md`](../risk-register.md) | Engineering limits and controls documented | Not a compliance claim |
| CI workflow | [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) | Enabled lint, test, evaluation, manifest, image, and GHCR jobs | See each run for its commit and status |
| Release identity | [`releases/schema.json`](../../releases/schema.json), [`example-laptop-2026-11-04.json`](../../releases/example-laptop-2026-11-04.json), [`../image-digests.md`](../image-digests.md) | Recorded code/config/image lineage | A digest is not deployment approval |
| Supply chain | [`../SUPPLY_CHAIN.md`](../SUPPLY_CHAIN.md) | Dependency and offline-build notes | Not an air-gapped build proof |

## Local verification

```bash
make install && make test
make eval
make validate   # additionally needs kubectl and kubeconform
```

This pack records a Tesseract OCR run and a held-out YOLO detector run on synthetic pages. The YOLO detection-recall gate failed (0.7613 vs 0.90). LLaVA still needs a GPU or serving endpoint and its own evaluation. This pack makes no LLaVA or GPU-deployment claim, and no production drawing-quality claim.

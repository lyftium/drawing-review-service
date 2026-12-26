# Drawing review service

![CI](https://github.com/lyftium/drawing-review-service/actions/workflows/ci.yml/badge.svg)

[Demo](docs/DEMO.md) · [Evidence](docs/evidence/README.md) · [Benchmark](BENCHMARK.md) · [Architecture](docs/architecture.md)

## Abstract

A drawing-analysis workflow is difficult to hand over when its models, inputs, and checks live in one local script. This repository separates that workflow into a FastAPI service with pluggable inference backends, typed results, a reproducible evaluation harness, and container plus local Kind packaging. The public stub evaluation uses 12 synthetic drawings and deterministic CPU stubs. Clean stubs pass every recorded release gate. The same harness with noisy stubs (drop rate 0.05, 4 px jitter, character error rate 0.03) still passes detection recall (0.9419 ≥ 0.9) and OCR character error rate (0.0233 ≤ 0.05), and fails business-defect recall (0.8333, threshold 0.95) and the clean-drawing false-alarm gate (0.75, threshold 0.1). The noisy release gate is Fail. Those stub figures test the harness. A separate Tesseract 5.3.4 run on the same 12 drawings, with stub localization, measured OCR character error rate 0.2045 (gate ≤ 0.05, Fail) and business-defect recall 0.5 (gate ≥ 0.95, Fail). That Tesseract run is not a YOLO or LLaVA score. A YOLOv8n detector trained from random initialization on this repository's synthetic generator (train seed 42, n=64) scored the held-out golden 12 drawings (seed 7): detection precision/recall/F1 at IoU 0.5 were 0.8551 / 0.7613 / 0.8055. Detection recall 0.7613 fails the frozen gate (≥ 0.90). That YOLO figure is a synthetic held-out detector score, not a production drawing score and not a LLaVA score. Recorded cluster evidence is local Kind; OpenShift overlays are manifests and were not applied to a live cluster.

Service FastAPI de revue de plans (stubs CPU, Tesseract OCR mesuré, YOLO synthétique mesuré, Kind local) — pas un score LLaVA ni un score de production.

**Keywords:** drawing review, FastAPI, evaluation gates, synthetic drawings, OCR, object detection, Kubernetes (Kind)

## 1. Method

The API accepts a multipart upload, validates input from magic bytes, and returns JSON or CSV. Responses use stable Pydantic schemas. The service exposes liveness, readiness, and metrics, and it keeps document content out of logs. Detector, OCR, and interpreter backends share one protocol. The default backends are deterministic CPU stubs (`stub-detector/1`, `stub-ocr/1`, `rules-interpreter/1`). Optional YOLO, Tesseract, and LLaVA-through-vLLM clients use the same interfaces. CI runs the stubs.

The harness generates 12 synthetic drawings with known labels (`drawing-review golden`). Images are produced locally and are not committed. Extraction metrics are detection precision, recall, and F1 at IoU 0.5, OCR character error rate, and field accuracy. Business metrics are defect precision, recall, and F1, drawing-verdict accuracy, and the false-alarm rate on clean drawings. The saved reports record these release thresholds: detection recall ≥ 0.9, OCR character error rate ≤ 0.05, business-defect recall ≥ 0.95, and clean-drawing false-alarm rate ≤ 0.1.

Both settings use dataset `c1cb983a34a79644`. The checked reports are stamped git `4770ecc04298`. Clean stubs use config `9fcfa453905c` (drop rate 0.0, jitter 0.0, character error rate 0.0). Noisy stubs use config `d862bbae80a8` (drop rate 0.05, jitter 4.0, character error rate 0.03). Saved reports: [`reports/eval-clean.md`](reports/eval-clean.md) and [`reports/eval-noisy.md`](reports/eval-noisy.md).

```bash
python -m venv .venv && . .venv/bin/activate
make install
make test
make eval
drawing-review golden --dir golden
drawing-review eval --data golden --report reports/eval-clean.md
DRW_STUB_CHAR_ERROR_RATE=0.03 DRW_STUB_DROP_RATE=0.05 DRW_STUB_JITTER_PX=4 \
  drawing-review eval --data golden --report reports/eval-noisy.md
```

`make test` does not need the generated images. `make eval` creates them and writes `reports/eval.md`. To serve the stub API:

```bash
uvicorn --factory drawing_review.api:app_factory --port 8080
curl -F file=@golden/images/syn-001.png localhost:8080/v1/analyze
```

Uploading generated `syn-001.png` returns one page, 14 regions, 2 errors, 0 warnings, and 14 items in `pending_review`. Excerpt of that stub response:

```json
{
  "pages": 1,
  "summary": {"regions": 14, "errors": 2, "warnings": 0, "pending_review": 14},
  "items": [{
    "region_id": "fcf-3",
    "kind": "fcf",
    "text": "PERP|0.05|C",
    "fields": {"characteristic": "PERP", "tolerance": 0.05, "datums": ["C"]},
    "status": "pending_review"
  }]
}
```

The full response also includes a byte-derived document id, findings, timings, and backend/config lineage. [Reproduce this request](docs/DEMO.md#requestresponse-example).

Packaging is a non-root container, kustomize overlays, CI manifest checks, and a recorded local Kind deployment with an evaluation job and rollback. `make validate` renders and checks manifests. It does not apply them. Kind transcripts are indexed in [`docs/evidence/README.md`](docs/evidence/README.md).

## 2. Results

Figures below are copied from the two saved reports on the same 12 drawings.

| Metric | Clean stubs | Noisy stubs |
|---|---:|---:|
| Detection precision @ IoU 0.5 | 1.0 | 1.0 |
| Detection recall @ IoU 0.5 | 1.0 | 0.9419 |
| Detection F1 @ IoU 0.5 | 1.0 | 0.9701 |
| Detection TP / FP / FN | 155 / 0 / 0 | 146 / 0 / 9 |
| OCR character error rate | 0.0 | 0.0233 |
| Field accuracy | 1.0 | 0.7658 |
| Business-defect precision / recall / F1 | 1.0 / 1.0 / 1.0 | 0.6667 / 0.8333 / 0.7407 |
| Business-defect TP / FP / FN | 12 / 0 / 0 | 10 / 5 / 2 |
| Drawing-verdict accuracy | 1.0 | 0.6667 |
| Clean-drawing false-alarm rate | 0.0 | 0.75 |
| Release gate | Pass | **Fail** |

Noisy-stub gates, as recorded: detection recall 0.9419 passes (≥ 0.9); OCR character error rate 0.0233 passes (≤ 0.05); business-defect recall 0.8333 fails (≥ 0.95); clean-drawing false-alarm rate 0.75 fails (≤ 0.1). Clean stubs pass all four gates. A misread datum can raise a false alarm while detection precision stays at 1.0 (noisy detection FP = 0).

A separate held-out check scored a tool-calling agent on generator text. [`bench/heldout_agent_eval.py`](bench/heldout_agent_eval.py) ran Qwen2.5-1.5B-Instruct Q4_K_M (SHA-256 `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`) through llama.cpp `llama-server` b13605, temperature 0, CPU, n=12, seed 22. The published golden seed is 7. No held-out drawing shares its region-text sequence with a golden drawing. Numbers below are copied from [`results/heldout-agent-eval-qwen25-1.5b-q4.json`](results/heldout-agent-eval-qwen25-1.5b-q4.json).

| Slice | n | Passed | Rate |
|---|---:|---:|---:|
| agent pass | 12 | 12 | 1.0 |
| retrieved the tasked drawing | 12 | 12 | 1.0 |
| called `apply_published_rules` | 12 | 12 | 1.0 |
| oracle: published verifier vs seeded defects | 12 | 12 | 1.0 |

The agent retrieved generator region id, kind, and text, then called the published checker and returned that checker's ERROR rule ids. Oracle 12/12 is a fixture check on the same generator text. This is not a production agent score, not a vision eval, and not a NASA/NIST CAD loop.

A real OCR backend was then run on the same golden 12 drawings (seed 7, dataset `c1cb983a34a79644`). Pass rule, frozen before scoring, is the existing `gates.yaml` release gates. Detector remained `stub-detector/1`, which reads PNG metadata. OCR was Tesseract 5.3.4 on each region crop with `--psm 7`, the same contract as `TesseractOcr`. Interpreter was `rules-interpreter/1`. Saved report: [`reports/eval-tesseract.md`](reports/eval-tesseract.md). Raw file: [`results/eval-tesseract-golden.json`](results/eval-tesseract-golden.json). Harness: [`bench/tesseract_golden_eval.py`](bench/tesseract_golden_eval.py).

| Metric | Tesseract 5.3.4 + stub detector |
|---|---:|
| Detection precision / recall / F1 @ IoU 0.5 | 1.0 / 1.0 / 1.0 (stub localization, not YOLO) |
| OCR character error rate | 0.2045 |
| Field accuracy | 0.5864 |
| Exact OCR string match | 44 / 155 |
| Parse success | 82 / 155 |
| Business-defect precision / recall / F1 | 0.75 / 0.5 / 0.6 |
| Business-defect TP / FP / FN | 6 / 2 / 6 |
| Drawing-verdict accuracy | 0.6667 |
| Clean-drawing false-alarm rate | 0.0 |
| Release gate | **Fail** |

Tesseract gates, as recorded: detection recall 1.0 passes (≥ 0.9) because localization is the stub; OCR character error rate 0.2045 fails (≤ 0.05); business-defect recall 0.5 fails (≥ 0.95); clean-drawing false-alarm rate 0.0 passes (≤ 0.1). LLaVA was not run: no GPU and no vLLM endpoint.

A YOLO detector was then trained only on this repository's synthetic generator and scored on the held-out golden set. Protocol frozen before training: [`bench/yolo_protocol.yaml`](bench/yolo_protocol.yaml). Train seed 42, n=64; validation-monitor seed 43, n=16; held-out golden seed 7, n=12, excluded from training. Architecture `yolov8n.yaml`, random initialization, no pretrained checkpoint, CPU, 30 epochs, imgsz 640, conf 0.25. Classes: `fcf`, `dimension`, `datum`, `title_block`, `bom_row`. Metric: detection precision, recall, and F1 at IoU 0.5 with the harness matcher. Pass rule: `extraction.detection.recall` ≥ 0.90. Saved report: [`reports/eval-yolo-heldout.md`](reports/eval-yolo-heldout.md). Raw file: [`results/eval-yolo-heldout.json`](results/eval-yolo-heldout.json). Weights SHA-256 `e4bfb763dbda2b24e1fd1c6016a8155e87bebbc08db2ce70ee9d19ca85290504` (`.pt` files are git-ignored). Train harness: [`bench/yolo_synth_train.py`](bench/yolo_synth_train.py). Score harness: [`bench/yolo_heldout_eval.py`](bench/yolo_heldout_eval.py).

| Metric | YOLOv8n held-out golden |
|---|---:|
| Detection precision @ IoU 0.5 | 0.8551 |
| Detection recall @ IoU 0.5 | 0.7613 |
| Detection F1 @ IoU 0.5 | 0.8055 |
| Detection TP / FP / FN | 118 / 20 / 37 |
| Detection-recall gate (≥ 0.90) | **Fail** |

This is a detector-only score on 12 synthetic drawings: precision 0.8551, recall 0.7613, F1 0.8055, detection-recall gate Fail. OCR and business gates were not run in the YOLO recording. Training-monitor metrics on seed 43 are not the published score. The same figures and limits are listed in the [evidence index](docs/evidence/README.md).

## 3. Limits

The public set is 12 synthetic drawings. Stub figures remain stub-backend results. The Tesseract figures are OCR on stub-localized crops of those synthetic pages, not a YOLO detector score and not a LLaVA score. The YOLO figures are a held-out detector score on those same synthetic pages after training on other generator drawings; they are not real industrial sheets and not a production detector score. Optional GPU serving manifests are outside CI, and this repository records no GPU-backed deployment. The held-out agent check uses generator text, one 1.5B Q4_K_M model, one CPU run, and n=12. It is not a production agent score, not a vision eval, and not a NASA/NIST CAD loop. Kind transcripts are local integration evidence, including an initial evaluation-packaging failure and a later successful run ([`docs/evidence/kind-apply/`](docs/evidence/kind-apply/)). OpenShift overlays are manifests; they were not applied to a live cluster ([`docs/openshift.md`](docs/openshift.md), [`docs/kserve.md`](docs/kserve.md)). The gateway and external authentication drawn in the architecture are proposed boundaries, outside this API. Report source hash `4770ecc04298` is the hash stored in the checked stub reports.

## Availability

[Demo](docs/DEMO.md) · [Evidence](docs/evidence/README.md) · [Evaluation](docs/mlops.md) · [Rollback](docs/rollback.md) · [Observability](docs/observability.md) · [Release controls](checklists/release-approval.md) · [Model card](docs/model-card.md) · [Data card](docs/data-card.md)

[MIT license](LICENSE). Synthetic fixtures are generated in this repository. Upstream model weights remain under their own licenses.

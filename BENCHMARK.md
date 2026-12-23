# Drawing-service evaluation benchmark

## What is measured

This benchmark tests the service's evaluation harness with **12 synthetic drawings and deterministic CPU stub backends**. It separates extraction from business-review correctness: detection precision/recall/F1 at IoU 0.5, OCR character error rate, field accuracy, business-defect P/R/F1, drawing-verdict accuracy, and clean-drawing false-alarm rate. Stub figures do **not** measure YOLO, Tesseract, VLM, or real-model drawing quality. A separate Tesseract 5.3.4 recording on the same 12 drawings is reported below. A held-out YOLO detector recording on those 12 drawings is reported after that.

No drawing images or source documents are published in this report. The repository generates disposable synthetic images locally.

## Exact commands

```bash
python -m venv .venv && . .venv/bin/activate
make install
drawing-review golden --dir golden

# Clean deterministic stubs
drawing-review eval --data golden --report reports/eval-clean.md

# Noisy deterministic stubs; expected to fail the business release gates
DRW_STUB_CHAR_ERROR_RATE=0.03 DRW_STUB_DROP_RATE=0.05 DRW_STUB_JITTER_PX=4   drawing-review eval --data golden --report reports/eval-noisy.md
```

The `make eval` shortcut generates the images and writes its default clean report to `reports/eval.md`.

Saved measured reports: [`reports/eval-clean.md`](reports/eval-clean.md) and [`reports/eval-noisy.md`](reports/eval-noisy.md).

## Results on the same 12 synthetic drawings

| Metric | Clean stubs | Noisy stubs |
|---|---:|---:|
| Detection precision @ IoU 0.5 | 1.0 | 1.0 |
| Detection recall @ IoU 0.5 | 1.0 | 0.9419 |
| Detection F1 @ IoU 0.5 | 1.0 | 0.9701 |
| Detection TP / FP / FN | 155 / 0 / 0 | 146 / 0 / 9 |
| OCR character error rate | 0.0 | 0.0233 |
| Field accuracy | 1.0 | 0.7658 |
| Business-defect precision / recall / F1 | 1.0 / 1.0 / 1.0 | 0.6667 / 0.8333 / 0.7407 |
| Drawing-verdict accuracy | 1.0 | 0.6667 |
| Clean-drawing false-alarm rate | 0.0 | 0.75 |
| Business release gate | Pass | **Fail** |

The noisy settings are 0.05 drop rate, 4-pixel jitter, and 0.03 character error rate. The individual gate thresholds and outcomes are retained verbatim in the saved reports.

## Interpretation and limits

Acceptable extraction recall can coexist with an unacceptable business result: noisy stubs reduced detection recall to 0.9419 but business-defect recall to 0.8333 and clean-drawing false-alarm rate to 0.75. That is why the service does not equate extracted-symbol quality with drawing-review correctness.

This is a small deterministic stub fixture. It provides repeatability and failure-path evidence, not a YOLO or LLaVA accuracy claim, a production quality guarantee, or evidence of GPU-backed deployment. The checked stub reports include their own config/dataset/backend lineage; their recorded source hash is retained rather than rewritten to look like the current revision.

## Tesseract OCR on the same 12 synthetic drawings

Pass rule, frozen before scoring: the existing `gates.yaml` thresholds (detection recall ≥ 0.90, OCR character error rate ≤ 0.05, business-defect recall ≥ 0.95, clean-drawing false-alarm rate ≤ 0.10). One run, n=12, golden seed 7, dataset `c1cb983a34a79644`.

```bash
drawing-review golden --dir golden
python3 bench/tesseract_golden_eval.py --data golden \
  --report reports/eval-tesseract.md \
  --json results/eval-tesseract-golden.json
```

Backends: `stub-detector/1` (PNG metadata, not pixels), Tesseract 5.3.4 (`--psm 7` on each region crop), `rules-interpreter/1`. Saved report: [`reports/eval-tesseract.md`](reports/eval-tesseract.md). Raw file: [`results/eval-tesseract-golden.json`](results/eval-tesseract-golden.json).

| Metric | Tesseract 5.3.4 + stub detector |
|---|---:|
| Detection precision / recall / F1 @ IoU 0.5 | 1.0 / 1.0 / 1.0 |
| OCR character error rate | 0.2045 |
| Field accuracy | 0.5864 |
| Business-defect precision / recall / F1 | 0.75 / 0.5 / 0.6 |
| Drawing-verdict accuracy | 0.6667 |
| Clean-drawing false-alarm rate | 0.0 |
| Release gate | **Fail** |

Detection 1.0 / 1.0 / 1.0 is stub localization, not YOLO. OCR character error rate 0.2045 fails the 0.05 gate. Business-defect recall 0.5 fails the 0.95 gate. Exact OCR string match was 44/155; parse success was 82/155. Common misses included dropped spaces (`DATUM A` → `DATUMA`), empty feature-control-frame reads, and `|` / `0` substitutions. LLaVA was not run (no GPU, no vLLM endpoint). CI does not install Tesseract.

## YOLO detector on held-out synthetic drawings

Pass rule, frozen before training and scoring: `extraction.detection.recall` ≥ 0.90 at IoU 0.5, from `gates.yaml`. Train seed 42, n=64. Held-out golden seed 7, n=12, dataset `c1cb983a34a79644`. The golden set was excluded from training. Architecture `yolov8n.yaml`, random initialization, CPU, 30 epochs, conf 0.25.

```bash
python bench/yolo_synth_train.py --work runs/yolo-synth
python bench/yolo_heldout_eval.py --weights runs/yolo-synth/best.pt \
  --report reports/eval-yolo-heldout.md \
  --json results/eval-yolo-heldout.json
```

Saved report: [`reports/eval-yolo-heldout.md`](reports/eval-yolo-heldout.md). Raw file: [`results/eval-yolo-heldout.json`](results/eval-yolo-heldout.json). Protocol: [`bench/yolo_protocol.yaml`](bench/yolo_protocol.yaml).

| Metric | YOLOv8n held-out golden |
|---|---:|
| Detection precision @ IoU 0.5 | 0.8551 |
| Detection recall @ IoU 0.5 | 0.7613 |
| Detection F1 @ IoU 0.5 | 0.8055 |
| Detection TP / FP / FN | 118 / 20 / 37 |
| Detection-recall gate | **Fail** |

Detection recall 0.7613 fails the 0.90 gate. This is a synthetic held-out detector score, not a production detector score, and not a score on real industrial sheets. CI does not install Ultralytics or train YOLO.

## Held-out drawing agent eval

A separate recording scores a tool-calling agent on generator region text, not on YOLO, Tesseract, or a VLM. Held-out seed 22, n=12, published golden seed 7. Qwen2.5-1.5B-Instruct Q4_K_M, llama.cpp b13605, temperature 0, CPU. The agent passed 12/12 after retrieving each drawing and calling `apply_published_rules`. The published verifier matched seeded defects on 12/12 from the same text. Harness: [`bench/heldout_agent_eval.py`](bench/heldout_agent_eval.py). Raw file: [`results/heldout-agent-eval-qwen25-1.5b-q4.json`](results/heldout-agent-eval-qwen25-1.5b-q4.json). This is not a production agent score, not a vision eval, and not a NASA/NIST CAD loop. CI does not download the model.

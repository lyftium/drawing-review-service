# Evidence

Start here after the [Demo](../DEMO.md). This index distinguishes recorded results from implementation scope.

| File | What it records | Boundary |
|---|---|---|
| [`laptop-smoke-2026-11-04.md`](laptop-smoke-2026-11-04.md) | Local CPU test run | No real model or GPU inference |
| [`reports/eval-clean.md`](../../reports/eval-clean.md) | Clean-stub evaluation on 12 synthetic drawings | Stub backends; not YOLO, Tesseract, or LLaVA |
| [`reports/eval-noisy.md`](../../reports/eval-noisy.md) | Noisy-stub evaluation on the same 12 drawings | Stub backends; noisy release gate Fail |
| [`reports/eval-tesseract.md`](../../reports/eval-tesseract.md) | Tesseract 5.3.4 OCR on the same 12 drawings | Stub localization; not YOLO or LLaVA; release gate Fail |
| [`results/eval-tesseract-golden.json`](../../results/eval-tesseract-golden.json) | Raw Tesseract recording behind that report | Same Tesseract run; OCR character error rate 0.2045 |
| [`results/heldout-agent-eval-qwen25-1.5b-q4.json`](../../results/heldout-agent-eval-qwen25-1.5b-q4.json) | Held-out tool-calling agent on generator text, n=12 | Generator text, not vision; not a YOLO, Tesseract, or VLM score |
| [`reports/eval-yolo-heldout.md`](../../reports/eval-yolo-heldout.md) | Held-out YOLO detection on 12 synthetic drawings | Synthetic sheets only; detection-recall gate Fail; not a production detector |
| [`results/eval-yolo-heldout.json`](../../results/eval-yolo-heldout.json) | Raw held-out YOLO recording behind that report | Same YOLO run; precision 0.8551, recall 0.7613, F1 0.8055 |
| [`kubeconform-2026-11-04.md`](kubeconform-2026-11-04.md) | Rendered manifest validation | Schema checks are not a cluster apply |
| [`kind-smoke-2026-11-04.md`](kind-smoke-2026-11-04.md) | Local Kind build, readiness, evaluation Job, image digest, and rollback | Stub backends on a local cluster |
| [`kind-apply/`](kind-apply/) | Transcripts behind the Kind smoke summary | Includes the initial evaluation packaging failure and subsequent successful run |
| [`RELEASE-PACK.md`](RELEASE-PACK.md) | Index of implementation and recorded release checks | Not a deployment approval |

Published Tesseract figures are copied from [`reports/eval-tesseract.md`](../../reports/eval-tesseract.md) and [`results/eval-tesseract-golden.json`](../../results/eval-tesseract-golden.json): OCR character error rate 0.2045, business-defect recall 0.5, release gate Fail. Detection 1.0 / 1.0 / 1.0 is stub localization. The held-out agent recording is generator text, not a vision eval.

Published held-out YOLO figures are copied from [`reports/eval-yolo-heldout.md`](../../reports/eval-yolo-heldout.md) and [`results/eval-yolo-heldout.json`](../../results/eval-yolo-heldout.json): n=12 synthetic drawings, detection precision 0.8551, recall 0.7613, F1 0.8055 at IoU 0.5, detection-recall gate Fail. These figures are not real industrial sheets and not a production detector score.

Public CI configuration is at [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml); the latest status is visible in the README badge and Actions tab. Test counts and statuses belong to the run at that commit rather than this static index.

Do not add undocumented timings, digests, or model metrics. The public golden set is synthetic; a passing software gate is not evidence of production drawing quality.

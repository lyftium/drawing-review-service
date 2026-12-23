# YOLO held-out detection (12 drawings)

git `8c8c3869bf7e` · dataset `c1cb983a34a79644` · weights `e4bfb763dbda2b24`
held-out golden seed 7 · train seed 42 · train n=64 · conf 0.25 · IoU 0.5

Synthetic drawings from this repository's generator. Not real industrial sheets.
Not a production detector score. Detector-only; OCR and business gates were not run.

## Detection
- P/R/F1 @IoU0.5: 0.8551 / 0.7613 / 0.8055 (tp=118 fp=20 fn=37)

## Frozen detection gate
- FAIL `extraction.detection.recall` = 0.7613 (needs >= 0.9)

**DETECTION GATE FAIL**

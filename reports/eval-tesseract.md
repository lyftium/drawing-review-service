# Tesseract evaluation report (12 drawings)

git `3b68a1e37529` · dataset `c1cb983a34a79644` · backends detector=stub-detector/1, ocr=tesseract 5.3.4, interpreter=rules-interpreter/1

stub-detector/1 reads PNG metadata; detection P/R/F1 is not YOLO quality.
OCR contract: region crop, tesseract --psm 7, same as TesseractOcr.

## Extraction
- detection P/R/F1 @IoU0.5: 1.0 / 1.0 / 1.0 (tp=155 fp=0 fn=0) — stub localization, not YOLO
- OCR character error rate: 0.2045
- field accuracy: 0.5864

## Business correctness
- defect P/R/F1: 0.75 / 0.5 / 0.6 (tp=6 fp=2 fn=6)
- drawing verdict accuracy: 0.6667
- false alarms on clean drawings: 0.0

## Gates
- PASS `extraction.detection.recall` = 1.0 (needs >= 0.9)
- FAIL `extraction.ocr_cer` = 0.2045 (needs <= 0.05)
- FAIL `business.defects.recall` = 0.5 (needs >= 0.95)
- PASS `business.clean_false_alarm_rate` = 0.0 (needs <= 0.1)

**RELEASE GATE FAILED**

Held-out generator-text agent 12/12 is a separate check and is not this score.

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results" / "eval-tesseract-golden.json"
REPORT = ROOT / "reports" / "eval-tesseract.md"


def test_tesseract_recording_keeps_frozen_gates_and_measured_numbers():
    report = json.loads(RESULT.read_text())
    assert report["n_drawings"] == 12
    assert report["lineage"]["dataset_hash"] == "c1cb983a34a79644"
    assert report["lineage"]["backends"]["detector"] == "stub-detector/1"
    assert report["lineage"]["backends"]["ocr"].startswith("tesseract 5.3.4")
    assert report["extraction"]["ocr_cer"] == 0.2045
    assert report["extraction"]["field_accuracy"] == 0.5864
    assert report["business"]["defects"]["recall"] == 0.5
    assert report["business"]["clean_false_alarm_rate"] == 0.0
    assert report["gates"]["passed"] is False
    values = {c["metric"]: c["value"] for c in report["gates"]["checks"]}
    assert values["extraction.ocr_cer"] == 0.2045
    assert values["business.defects.recall"] == 0.5
    text = REPORT.read_text()
    assert "0.2045" in text
    assert "stub localization, not YOLO" in text
    assert "not this score" in text

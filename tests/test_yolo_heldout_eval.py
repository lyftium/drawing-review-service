import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results" / "eval-yolo-heldout.json"
REPORT = ROOT / "reports" / "eval-yolo-heldout.md"


def test_yolo_heldout_recording_keeps_frozen_gate_and_measured_numbers():
    report = json.loads(RESULT.read_text())
    assert report["n_drawings"] == 12
    assert report["held_out_seed"] == 7
    assert report["train_seed"] == 42
    assert report["train_n"] == 64
    assert report["lineage"]["dataset_hash"] == "c1cb983a34a79644"
    assert report["lineage"]["pretrained"] is False
    detection = report["extraction"]["detection"]
    assert detection["precision"] == 0.8551
    assert detection["recall"] == 0.7613
    assert detection["f1"] == 0.8055
    assert detection["tp"] == 118
    assert detection["fp"] == 20
    assert detection["fn"] == 37
    assert report["gate"]["metric"] == "extraction.detection.recall"
    assert report["gate"]["min"] == 0.9
    assert report["gate"]["value"] == 0.7613
    assert report["gate"]["passed"] is False
    text = REPORT.read_text()
    assert "0.7613" in text
    assert "DETECTION GATE FAIL" in text
    assert "Not a production detector score" in text

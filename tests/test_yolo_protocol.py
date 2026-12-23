import json
import sys
from pathlib import Path

import yaml

from drawing_review.schemas import RegionKind

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))

PROTOCOL = yaml.safe_load((ROOT / "bench" / "yolo_protocol.yaml").read_text())
GATES = yaml.safe_load((ROOT / "src" / "drawing_review" / "evaluation" / "gates.yaml").read_text())
MANIFEST = json.loads((ROOT / "golden" / "manifest.json").read_text())


def test_protocol_classes_match_region_kind():
    assert PROTOCOL["classes"] == [k.value for k in RegionKind]


def test_held_out_is_golden_and_excluded_from_training():
    assert PROTOCOL["held_out"]["seed"] == MANIFEST["seed"] == 7
    assert PROTOCOL["held_out"]["n"] == MANIFEST["n"] == 12
    assert PROTOCOL["held_out"]["excluded_from_training"] is True
    assert PROTOCOL["train"]["seed"] != PROTOCOL["held_out"]["seed"]
    assert PROTOCOL["val_monitor"]["seed"] != PROTOCOL["held_out"]["seed"]
    assert PROTOCOL["score"]["split"] == "held_out"


def test_pass_rule_is_existing_detection_recall_gate():
    detection = next(g for g in GATES["gates"] if g["metric"] == "extraction.detection.recall")
    assert PROTOCOL["score"]["pass_rule"]["metric"] == detection["metric"]
    assert PROTOCOL["score"]["pass_rule"]["min"] == detection["min"]
    assert PROTOCOL["score"]["iou_match"] == 0.5
    assert PROTOCOL["model"]["pretrained"] is False
    assert PROTOCOL["model"]["architecture"] == "yolov8n.yaml"

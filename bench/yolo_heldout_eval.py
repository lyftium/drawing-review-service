"""Score a drawing-trained YOLO detector on the held-out golden drawings.

The pass rule is the frozen detection-recall gate in ``bench/yolo_protocol.yaml``.
Score the held-out golden set only. Do not treat training-set metrics as the
published result.

    python bench/yolo_heldout_eval.py --weights runs/yolo-synth/best.pt \\
      --json results/eval-yolo-heldout.json --report reports/eval-yolo-heldout.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import yaml
from PIL import Image

from drawing_review.evaluation.metrics import match_boxes, prf
from drawing_review.lineage import dataset_hash, git_sha
from drawing_review.schemas import BBox
from drawing_review.synth.golden import ensure_images

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = Path(__file__).with_name("yolo_protocol.yaml")
GOLDEN = ROOT / "golden"


def load_protocol() -> dict:
    return yaml.safe_load(PROTOCOL_PATH.read_text())


def _bbox(raw: list[float] | tuple[float, float, float, float]) -> BBox:
    x0, y0, x1, y1 = raw
    return BBox(x0=float(x0), y0=float(y0), x1=float(x1), y1=float(y1))


def score_heldout(weights: Path, protocol: dict) -> dict:
    from ultralytics import YOLO

    ensure_images(GOLDEN)
    classes = set(protocol["classes"])
    conf = float(protocol["score"]["conf"])
    iou_min = float(protocol["score"]["iou_match"])
    model = YOLO(str(weights))
    names = model.names
    loaded = {str(v) for v in names.values()}
    if loaded != classes:
        raise SystemExit(
            f"model class map {sorted(loaded)} does not match protocol {sorted(classes)}"
        )

    tp = fp = fn = 0
    per_drawing = []
    label_paths = sorted((GOLDEN / "labels").glob("*.json"))
    image_paths = []
    for label_path in label_paths:
        label = json.loads(label_path.read_text())
        image_path = GOLDEN / "images" / label["file"]
        image_paths.append(image_path)
        image = Image.open(image_path).convert("RGB")
        pred_res = model.predict(image, device="cpu", conf=conf, verbose=False)[0]
        pred = []
        if pred_res.boxes is not None:
            for i, (box, cls, score) in enumerate(
                zip(
                    pred_res.boxes.xyxy.tolist(),
                    pred_res.boxes.cls.tolist(),
                    pred_res.boxes.conf.tolist(),
                    strict=True,
                )
            ):
                kind = str(names[int(cls)])
                if kind not in classes:
                    continue
                pred.append((f"p{i}", kind, _bbox(box), float(score)))
        truth = [(r["id"], r["kind"], _bbox(r["bbox"])) for r in label["regions"]]
        pairs = match_boxes(
            [(pid, kind, box) for pid, kind, box, _ in pred],
            truth,
            iou_min=iou_min,
        )
        d_tp = len(pairs)
        d_fp = len(pred) - d_tp
        d_fn = len(truth) - d_tp
        tp += d_tp
        fp += d_fp
        fn += d_fn
        per_drawing.append(
            {
                "file": label["file"],
                "n_truth": len(truth),
                "n_pred": len(pred),
                "tp": d_tp,
                "fp": d_fp,
                "fn": d_fn,
            }
        )

    detection = prf(tp, fp, fn)
    recall = detection["recall"]
    gate_min = float(protocol["score"]["pass_rule"]["min"])
    passed = recall >= gate_min
    report = {
        "n_drawings": len(label_paths),
        "held_out_seed": protocol["held_out"]["seed"],
        "train_seed": protocol["train"]["seed"],
        "train_n": protocol["train"]["n"],
        "classes": protocol["classes"],
        "conf": conf,
        "iou_match": iou_min,
        "extraction": {"detection": detection},
        "gate": {
            "metric": protocol["score"]["pass_rule"]["metric"],
            "min": gate_min,
            "value": recall,
            "passed": passed,
        },
        "per_drawing": per_drawing,
        "lineage": {
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "git_sha": git_sha(),
            "dataset_hash": dataset_hash(label_paths + image_paths),
            "weights": str(weights),
            "weights_sha256": hashlib.sha256(weights.read_bytes()).hexdigest(),
            "architecture": protocol["model"]["architecture"],
            "pretrained": protocol["model"]["pretrained"],
            "device": "cpu",
        },
        "limits": protocol["limits"],
    }
    return report


def render_markdown(report: dict) -> str:
    d = report["extraction"]["detection"]
    g = report["gate"]
    ln = report["lineage"]
    verdict = "PASS" if g["passed"] else "FAIL"
    lines = [
        f"# YOLO held-out detection ({report['n_drawings']} drawings)",
        "",
        f"git `{ln['git_sha']}` · dataset `{ln['dataset_hash']}`"
        f" · weights `{ln['weights_sha256'][:16]}`",
        f"held-out golden seed {report['held_out_seed']} · train seed {report['train_seed']}"
        f" · train n={report['train_n']} · conf {report['conf']} · IoU {report['iou_match']}",
        "",
        "Synthetic drawings from this repository's generator. Not real industrial sheets.",
        "Not a production detector score. Detector-only; OCR and business gates were not run.",
        "",
        "## Detection",
        f"- P/R/F1 @IoU{report['iou_match']}: {d['precision']} / {d['recall']} / {d['f1']}"
        f" (tp={d['tp']} fp={d['fp']} fn={d['fn']})",
        "",
        "## Frozen detection gate",
        f"- {verdict} `{g['metric']}` = {g['value']} (needs >= {g['min']})",
        "",
        f"**DETECTION GATE {verdict}**",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--json", type=Path, default=ROOT / "results" / "eval-yolo-heldout.json")
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "eval-yolo-heldout.md")
    args = parser.parse_args(argv)
    protocol = load_protocol()
    if not args.weights.is_file():
        raise SystemExit(f"weights not found: {args.weights}")
    report = score_heldout(args.weights, protocol)
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(report, indent=2) + "\n")
    md = render_markdown(report)
    args.report.write_text(md)
    print(md)
    return 0 if report["gate"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

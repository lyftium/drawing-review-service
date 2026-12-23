"""Train a YOLO detector on this repository's synthetic drawing generator.

The split, seeds, classes, metric, and pass rule are frozen in
``bench/yolo_protocol.yaml`` before this script is run. Training uses
architecture YAML and random initialization. It does not load COCO or other
unrelated checkpoints. The golden seed-7 set is excluded from training.

    python bench/yolo_synth_train.py --work runs/yolo-synth
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import yaml

from drawing_review.synth.generate import H, W, generate_set
from drawing_review.synth.golden import ensure_images

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = Path(__file__).with_name("yolo_protocol.yaml")
GOLDEN = ROOT / "golden"


def load_protocol() -> dict:
    return yaml.safe_load(PROTOCOL_PATH.read_text())


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _yolo_line(kind: str, bbox: list[int], class_to_id: dict[str, int]) -> str:
    x0, y0, x1, y1 = bbox
    xc = ((x0 + x1) / 2) / W
    yc = ((y0 + y1) / 2) / H
    bw = (x1 - x0) / W
    bh = (y1 - y0) / H
    return f"{class_to_id[kind]} {xc:.6f} {yc:.6f} {bw:.6f} {bh:.6f}"


def _convert_split(
    src: Path, dest_images: Path, dest_labels: Path, class_to_id: dict[str, int]
) -> int:
    dest_images.mkdir(parents=True, exist_ok=True)
    dest_labels.mkdir(parents=True, exist_ok=True)
    n = 0
    for label_path in sorted((src / "labels").glob("*.json")):
        label = json.loads(label_path.read_text())
        image_src = src / "images" / label["file"]
        stem = Path(label["file"]).stem
        shutil.copyfile(image_src, dest_images / f"{stem}.png")
        lines = [_yolo_line(r["kind"], r["bbox"], class_to_id) for r in label["regions"]]
        (dest_labels / f"{stem}.txt").write_text("\n".join(lines) + ("\n" if lines else ""))
        n += 1
    return n


def _label_fingerprint(labels_dir: Path) -> set[str]:
    out = set()
    for path in sorted(labels_dir.glob("*.json")):
        payload = json.loads(path.read_text())
        key = json.dumps(
            [(r["kind"], r["bbox"], r["text"]) for r in payload["regions"]],
            separators=(",", ":"),
        )
        out.add(hashlib.sha256(key.encode()).hexdigest())
    return out


def prepare_dataset(work: Path, protocol: dict) -> Path:
    classes = list(protocol["classes"])
    class_to_id = {name: i for i, name in enumerate(classes)}
    raw = work / "raw"
    yolo = work / "yolo"
    if yolo.exists():
        shutil.rmtree(yolo)

    generate_set(raw / "train", protocol["train"]["n"], protocol["train"]["seed"])
    generate_set(raw / "val", protocol["val_monitor"]["n"], protocol["val_monitor"]["seed"])
    ensure_images(GOLDEN)

    golden_fp = _label_fingerprint(GOLDEN / "labels")
    train_fp = _label_fingerprint(raw / "train" / "labels")
    val_fp = _label_fingerprint(raw / "val" / "labels")
    leak = (train_fp | val_fp) & golden_fp
    if leak:
        raise SystemExit(f"held-out golden labels leaked into train/val: {len(leak)}")

    n_train = _convert_split(
        raw / "train", yolo / "images" / "train", yolo / "labels" / "train", class_to_id
    )
    n_val = _convert_split(
        raw / "val", yolo / "images" / "val", yolo / "labels" / "val", class_to_id
    )
    if n_train != protocol["train"]["n"] or n_val != protocol["val_monitor"]["n"]:
        raise SystemExit("generated split size does not match the frozen protocol")

    data = {
        "path": str(yolo.resolve()),
        "train": "images/train",
        "val": "images/val",
        "names": {i: name for i, name in enumerate(classes)},
        "nc": len(classes),
    }
    data_yaml = yolo / "data.yaml"
    data_yaml.write_text(yaml.safe_dump(data, sort_keys=False))
    return data_yaml


def _assert_no_pretrained_weights() -> None:
    forbidden = []
    for root in (ROOT, Path.cwd()):
        if not root.exists():
            continue
        for path in root.rglob("*.pt"):
            if ".venv" in path.parts or "site-packages" in path.parts:
                continue
            forbidden.append(str(path))
    if forbidden:
        raise SystemExit(
            "refusing to train: unexpected .pt files present before random init: "
            + ", ".join(forbidden[:8])
        )


def train(work: Path, protocol: dict) -> Path:
    from ultralytics import YOLO

    _assert_no_pretrained_weights()
    data_yaml = prepare_dataset(work, protocol)
    hp = protocol["train_hparams"]
    model = YOLO(protocol["model"]["architecture"])
    if getattr(model, "ckpt_path", None):
        raise SystemExit(f"architecture load produced a checkpoint path: {model.ckpt_path}")

    results = model.train(
        data=str(data_yaml),
        epochs=hp["epochs"],
        imgsz=hp["imgsz"],
        batch=hp["batch"],
        device=hp["device"],
        seed=hp["seed"],
        workers=hp["workers"],
        patience=hp["patience"],
        amp=hp["amp"],
        pretrained=hp["pretrained"],
        mosaic=hp["mosaic"],
        fliplr=hp["fliplr"],
        flipud=hp["flipud"],
        hsv_h=hp["hsv_h"],
        hsv_s=hp["hsv_s"],
        plots=hp["plots"],
        project=str(work / "ultralytics"),
        name="train",
        exist_ok=True,
        verbose=True,
    )
    best = Path(results.save_dir) / "weights" / "best.pt"
    if not best.is_file():
        raise SystemExit(f"training finished without {best}")
    published = work / "best.pt"
    shutil.copyfile(best, published)
    record = {
        "kind": "yolo-synth-train",
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        "protocol": protocol,
        "weights": str(published),
        "weights_sha256": _sha256(published),
        "ultralytics_save_dir": str(results.save_dir),
        "held_out_scored": False,
        "note": "Training monitor metrics are not the published held-out score.",
    }
    (work / "train-record.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps({"weights": str(published), "sha256": record["weights_sha256"]}, indent=2))
    return published


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=ROOT / "runs" / "yolo-synth")
    args = parser.parse_args(argv)
    os.environ.setdefault("YOLO_OFFLINE", "true")
    protocol = load_protocol()
    args.work.mkdir(parents=True, exist_ok=True)
    train(args.work, protocol)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

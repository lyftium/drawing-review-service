"""Measure Tesseract OCR on the golden synthetic drawings.

The packaged ``drawing-review eval`` harness needs pydantic v2. This script
repeats the same extraction and business scores with the standard library plus
Pillow, PyYAML, and the system Tesseract binary.

Detector: stub, reading PNG ``drw:annotations`` (same as clean stubs). Detection
P/R/F1 from that path is stub localization, not YOLO.
OCR: Tesseract 5, region crop, ``--psm 7``, matching ``TesseractOcr``.
Interpreter: the published rules parser and checker.

This is not a vision score for the held-out generator-text agent check.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess  # noqa: S404
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import yaml
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
GATES_PATH = ROOT / "src" / "drawing_review" / "evaluation" / "gates.yaml"
ANNOTATION_KEY = "drw:annotations"

FIELDS = [
    "characteristic",
    "tolerance",
    "datums",
    "nominal",
    "upper",
    "lower",
    "datum_letter",
    "part_number",
    "revision",
    "item",
    "quantity",
]
CHARACTERISTICS = {
    "POS",
    "FLAT",
    "STRAIGHT",
    "CIRC",
    "CYL",
    "PERP",
    "PARA",
    "ANG",
    "PROF",
    "RUNOUT",
    "CONC",
}
FORM = {"FLAT", "STRAIGHT", "CIRC", "CYL"}
NEEDS_DATUM = {"POS", "PERP", "PARA", "ANG", "RUNOUT", "CONC"}
_NUM = r"[-+]?\d+(?:\.\d+)?"
_DIM = re.compile(rf"^(?:DIA\s+)?(?P<nom>{_NUM})\s+(?P<up>{_NUM})\s*/\s*(?P<lo>{_NUM})$")
_DATUM = re.compile(r"^DATUM\s+(?P<l>[A-Z])$")
_TITLE = re.compile(r"PN:\s*(?P<pn>[A-Z0-9-]+)?(?:\s+REV:\s*(?P<rev>[A-Z0-9]+))?")
_BOM = re.compile(r"^(?P<item>\d+)\s*\|\s*(?P<pn>[A-Z0-9-]+)\s*\|\s*QTY\s+(?P<qty>-?\d+)$")
MAX_TOLERANCE_MM = 5.0
TARGET_LONG_SIDE = 2000


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(pred: str, truth: str) -> float:
    return levenshtein(pred, truth) / max(len(truth), 1)


def iou(a: list[float], b: list[float]) -> float:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def match_boxes(
    pred: list[tuple[str, str, list[float]]],
    truth: list[tuple[str, str, list[float]]],
    iou_min: float = 0.5,
) -> list[tuple[str, str]]:
    pairs = []
    for pid, pk, pb in pred:
        for tid, tk, tb in truth:
            if pk == tk:
                score = iou(pb, tb)
                if score >= iou_min:
                    pairs.append((score, pid, tid))
    pairs.sort(reverse=True)
    used_p, used_t, out = set(), set(), []
    for _, pid, tid in pairs:
        if pid not in used_p and tid not in used_t:
            used_p.add(pid)
            used_t.add(tid)
            out.append((pid, tid))
    return out


def prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {
        "precision": round(p, 4),
        "recall": round(r, 4),
        "f1": round(f, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
    }


def parse(region_id: str, kind: str, text: str) -> dict:
    t = " ".join(text.strip().upper().split())
    empty = {
        "region_id": region_id,
        "kind": kind,
        "characteristic": None,
        "tolerance": None,
        "datums": [],
        "nominal": None,
        "upper": None,
        "lower": None,
        "datum_letter": None,
        "part_number": None,
        "revision": None,
        "item": None,
        "quantity": None,
        "parse_ok": True,
    }
    try:
        if kind == "fcf":
            parts = [p.strip() for p in t.split("|")]
            if parts[0] not in CHARACTERISTICS or len(parts) < 2:
                return {**empty, "parse_ok": False}
            return {
                **empty,
                "characteristic": parts[0],
                "tolerance": float(parts[1]),
                "datums": [p for p in parts[2:] if p],
            }
        if kind == "dimension":
            m = _DIM.match(t)
            if not m:
                return {**empty, "parse_ok": False}
            return {
                **empty,
                "nominal": float(m["nom"]),
                "upper": float(m["up"]),
                "lower": float(m["lo"]),
            }
        if kind == "datum":
            m = _DATUM.match(t)
            if not m:
                return {**empty, "parse_ok": False}
            return {**empty, "datum_letter": m["l"]}
        if kind == "title_block":
            m = _TITLE.search(t)
            if not m:
                return {**empty, "parse_ok": False}
            return {**empty, "part_number": m["pn"], "revision": m["rev"]}
        if kind == "bom_row":
            m = _BOM.match(t)
            if not m:
                return {**empty, "parse_ok": False}
            return {
                **empty,
                "item": int(m["item"]),
                "part_number": m["pn"],
                "quantity": int(m["qty"]),
            }
    except (ValueError, IndexError):
        pass
    return {**empty, "parse_ok": False}


def check_document(items: list[dict]) -> tuple[dict[str, list[str]], list[str]]:
    datums = {i["datum_letter"] for i in items if i["kind"] == "datum" and i["datum_letter"]}
    per_region: dict[str, list[str]] = {}
    for it in items:
        rules: list[str] = []
        if not it["parse_ok"]:
            per_region[it["region_id"]] = []  # R009 is a warning, not an ERROR
            continue
        if it["kind"] == "fcf":
            missing = [d for d in it["datums"] if d not in datums]
            if missing:
                rules.append("R001")
            if it["characteristic"] in FORM and it["datums"]:
                rules.append("R002")
            if it["characteristic"] in NEEDS_DATUM and not it["datums"]:
                rules.append("R003")
            if it["tolerance"] is None or not (0 < it["tolerance"] <= MAX_TOLERANCE_MM):
                rules.append("R004")
        elif it["kind"] == "dimension":
            if it["upper"] is None or it["lower"] is None or it["upper"] <= it["lower"]:
                rules.append("R005")
        elif it["kind"] == "bom_row":
            if it["quantity"] is None or it["quantity"] <= 0:
                rules.append("R007")
        per_region[it["region_id"]] = rules

    doc: list[str] = []
    titles = [i for i in items if i["kind"] == "title_block" and i["parse_ok"]]
    if not titles or not titles[0]["part_number"] or not titles[0]["revision"]:
        doc.append("R006")
    counts = Counter(i["item"] for i in items if i["kind"] == "bom_row" and i["item"] is not None)
    for _item_no, n in counts.items():
        if n > 1:
            doc.append("R008")
    return per_region, doc


def preprocess(img: Image.Image) -> Image.Image:
    gray = ImageOps.grayscale(img)
    long_side = max(gray.size)
    if long_side > TARGET_LONG_SIDE:
        scale = TARGET_LONG_SIDE / long_side
        gray = gray.resize(
            (round(gray.width * scale), round(gray.height * scale)), Image.Resampling.LANCZOS
        )
    return ImageOps.autocontrast(gray)


def tesseract_version() -> str:
    out = subprocess.run(  # noqa: S603
        ["tesseract", "--version"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    first = (out.stdout or out.stderr).splitlines()[0]
    return first.strip()


def ocr_crop(crop: Image.Image) -> tuple[str, float]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "crop.png"
        crop.save(path)
        out = subprocess.run(  # noqa: S603
            ["tesseract", str(path), "stdout", "--psm", "7", "tsv"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        )
    words: list[str] = []
    confs: list[float] = []
    for i, line in enumerate(out.stdout.splitlines()):
        if i == 0:
            continue
        cols = line.split("\t")
        if len(cols) < 12:
            continue
        text = cols[11]
        if not text.strip():
            continue
        words.append(text)
        conf = float(cols[10])
        if conf >= 0:
            confs.append(conf)
    conf = (sum(confs) / len(confs) / 100) if confs else 0.0
    return " ".join(words), round(conf, 3)


def stub_detect(img: Image.Image) -> list[dict]:
    raw = img.text.get(ANNOTATION_KEY) if hasattr(img, "text") else None
    if not raw:
        raw = img.info.get(ANNOTATION_KEY)
    if not raw:
        return []
    regions = []
    for a in json.loads(raw):
        regions.append(
            {
                "id": a["id"],
                "kind": a["kind"],
                "bbox": [float(v) for v in a["bbox"]],
            }
        )
    return regions


def dataset_hash(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.name.encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()[:16]


def git_sha() -> str:
    out = subprocess.run(  # noqa: S603
        ["git", "rev-parse", "--short=12", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=2,
        check=False,
        cwd=ROOT,
    )
    return out.stdout.strip() or "unknown"


def apply_gates(report: dict, gates: dict) -> dict:
    checks = []
    for g in gates["gates"]:
        cur = report
        for part in g["metric"].split("."):
            cur = cur[part]
        value = cur
        ok = value is not None and (value >= g["min"] if "min" in g else value <= g["max"])
        checks.append({**g, "value": value, "passed": bool(ok)})
    return {"passed": all(c["passed"] for c in checks), "checks": checks}


def evaluate(data_dir: Path) -> dict:
    labels = sorted((data_dir / "labels").glob("*.json"))
    images = [data_dir / "images" / json.loads(p.read_text())["file"] for p in labels]
    tp = fp = fn = 0
    cer_sum, cer_n = 0.0, 0
    field_ok = field_n = 0
    b_tp = b_fp = b_fn = 0
    verdict_ok = clean_n = clean_flagged = 0
    per_drawing = []
    ocr_rows = []

    for label_path, img_path in zip(labels, images, strict=True):
        label = json.loads(label_path.read_text())
        raw = Image.open(img_path)
        raw.load()
        detected = stub_detect(raw)
        page = preprocess(raw)

        items = []
        pred = []
        for region in detected:
            x0, y0, x1, y1 = region["bbox"]
            crop = page.crop((int(x0), int(y0), int(x1), int(y1)))
            text, conf = ocr_crop(crop)
            parsed = parse(region["id"], region["kind"], text)
            items.append(parsed)
            pred.append((region["id"], region["kind"], region["bbox"]))
            ocr_rows.append(
                {
                    "file": label["file"],
                    "region_id": region["id"],
                    "kind": region["kind"],
                    "pred": text,
                    "confidence": conf,
                }
            )

        truth = [(r["id"], r["kind"], [float(v) for v in r["bbox"]]) for r in label["regions"]]
        pairs = match_boxes(pred, truth)
        tp += len(pairs)
        fp += len(pred) - len(pairs)
        fn += len(truth) - len(pairs)

        by_pred_text = {
            row["region_id"]: row["pred"] for row in ocr_rows if row["file"] == label["file"]
        }
        by_pred_fields = {i["region_id"]: i for i in items}
        by_truth = {r["id"]: r for r in label["regions"]}
        drawing_ocr = []
        for pid, tid in pairs:
            text = by_pred_text[pid]
            t = by_truth[tid]
            cer_sum += cer(text, t["text"])
            cer_n += 1
            gold = parse(tid, t["kind"], t["text"])
            item = by_pred_fields[pid]
            for f in FIELDS:
                g = gold[f]
                if g in (None, []):
                    continue
                field_n += 1
                field_ok += item[f] == g
            drawing_ocr.append(
                {
                    "region_id": tid,
                    "kind": t["kind"],
                    "truth": t["text"],
                    "pred": text,
                    "cer": round(cer(text, t["text"]), 4),
                    "parse_ok": item["parse_ok"],
                }
            )

        per_region, doc_rules = check_document(items)
        raised = {rule for rules in per_region.values() for rule in rules}
        raised |= set(doc_rules)
        expected = {d["rule_id"] for d in label["defects"]}
        b_tp += len(raised & expected)
        b_fp += len(raised - expected)
        b_fn += len(expected - raised)
        verdict_ok += bool(raised) == bool(expected)
        if not expected:
            clean_n += 1
            clean_flagged += bool(raised)
        per_drawing.append(
            {
                "file": label["file"],
                "expected": sorted(expected),
                "raised": sorted(raised),
                "ocr": drawing_ocr,
            }
        )

    n = len(labels)
    report = {
        "n_drawings": n,
        "extraction": {
            "detection": prf(tp, fp, fn),
            "ocr_cer": round(cer_sum / cer_n, 4) if cer_n else None,
            "field_accuracy": round(field_ok / field_n, 4) if field_n else None,
        },
        "business": {
            "defects": prf(b_tp, b_fp, b_fn),
            "verdict_accuracy": round(verdict_ok / n, 4) if n else None,
            "clean_false_alarm_rate": round(clean_flagged / clean_n, 4) if clean_n else None,
        },
        "per_drawing": per_drawing,
        "ocr_regions": cer_n,
        "field_n": field_n,
        "field_ok": field_ok,
    }
    report["gates"] = apply_gates(report, yaml.safe_load(GATES_PATH.read_text()))
    report["lineage"] = {
        "kind": "eval-tesseract",
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": git_sha(),
        "backends": {
            "detector": "stub-detector/1",
            "ocr": tesseract_version(),
            "interpreter": "rules-interpreter/1",
        },
        "dataset_hash": dataset_hash(labels + images),
        "detector_note": (
            "stub-detector/1 reads PNG metadata; detection P/R/F1 is not YOLO quality"
        ),
        "ocr_contract": "region crop, tesseract --psm 7, same as TesseractOcr",
        "pass_rule": [
            "extraction.detection.recall >= 0.90",
            "extraction.ocr_cer <= 0.05",
            "business.defects.recall >= 0.95",
            "business.clean_false_alarm_rate <= 0.10",
        ],
    }
    return report


def render_markdown(report: dict) -> str:
    ex, bu, ln = report["extraction"], report["business"], report["lineage"]
    d, bd = ex["detection"], bu["defects"]
    lines = [
        f"# Tesseract evaluation report ({report['n_drawings']} drawings)",
        "",
        f"git `{ln['git_sha']}` · dataset `{ln['dataset_hash']}` · backends "
        + ", ".join(f"{k}={v}" for k, v in ln["backends"].items()),
        "",
        ln["detector_note"] + ".",
        f"OCR contract: {ln['ocr_contract']}.",
        "",
        "## Extraction",
        f"- detection P/R/F1 @IoU0.5: {d['precision']} / {d['recall']} / {d['f1']}"
        f" (tp={d['tp']} fp={d['fp']} fn={d['fn']}) — stub localization, not YOLO",
        f"- OCR character error rate: {ex['ocr_cer']}",
        f"- field accuracy: {ex['field_accuracy']}",
        "",
        "## Business correctness",
        f"- defect P/R/F1: {bd['precision']} / {bd['recall']} / {bd['f1']}"
        f" (tp={bd['tp']} fp={bd['fp']} fn={bd['fn']})",
        f"- drawing verdict accuracy: {bu['verdict_accuracy']}",
        f"- false alarms on clean drawings: {bu['clean_false_alarm_rate']}",
        "",
        "## Gates",
    ]
    for c in report["gates"]["checks"]:
        bound = f">= {c['min']}" if "min" in c else f"<= {c['max']}"
        lines.append(
            f"- {'PASS' if c['passed'] else 'FAIL'} `{c['metric']}` = {c['value']}"
            f" (needs {bound})"
        )
    lines.append("")
    verdict = "PASSED" if report["gates"]["passed"] else "FAILED"
    lines.append(f"**RELEASE GATE {verdict}**")
    lines.append("")
    lines.append(
        "Held-out generator-text agent 12/12 is a separate check and is not this score."
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tesseract-golden-eval")
    ap.add_argument("--data", type=Path, default=ROOT / "golden")
    ap.add_argument("--report", type=Path, default=None)
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args(argv)
    report = evaluate(args.data)
    md = render_markdown(report)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(md)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2) + "\n")
    print(md)
    print(json.dumps(report["gates"], indent=2))
    return 0 if report["gates"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

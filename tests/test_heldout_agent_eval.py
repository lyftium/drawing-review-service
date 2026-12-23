import json
import sys
from pathlib import Path

from drawing_review.synth.generate import generate_set

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))

import heldout_agent_eval as ev  # noqa: E402


def test_heldout_seed_oracle_matches_seeded_defects(tmp_path):
    generate_set(tmp_path, ev.N_DRAWINGS, ev.HELDOUT_SEED)
    labels = ev.load_labels(tmp_path)
    oracle = ev.run_oracle(labels)
    assert oracle["matched"] == ev.N_DRAWINGS
    overlap = ev.overlap_with_golden(labels, ROOT / "golden" / "labels")
    assert overlap["drawing_region_text_sequences"] == 0
    clean = sum(1 for label in labels.values() if not label["defects"])
    assert clean == 4
    assert sum(len(label["defects"]) for label in labels.values()) == 11


def test_retrieve_hides_seeded_defects(tmp_path):
    generate_set(tmp_path, ev.N_DRAWINGS, ev.HELDOUT_SEED)
    labels = ev.load_labels(tmp_path)
    tools = ev.HeldoutTools(labels)
    payload = tools.dispatch("retrieve_drawing_evidence", {"drawing_id": "syn-001"})
    assert "defects" not in payload
    assert payload["regions"]
    assert set(payload["regions"][0]) == {"id", "kind", "text"}
    listed = json.dumps(tools.dispatch("list_heldout_drawings", {}))
    assert "R00" not in listed


def test_score_requires_retrieve_and_exact_rule_ids():
    scored = ev.score_run(
        "syn-001",
        ["R006"],
        [
            {
                "name": "retrieve_drawing_evidence",
                "arguments": {"drawing_id": "syn-001"},
                "result": {},
            }
        ],
        {"drawing_id": "syn-001", "error_rule_ids": ["R006"]},
    )
    assert scored["pass"] is True
    missed = ev.score_run(
        "syn-001",
        ["R006"],
        [],
        {"drawing_id": "syn-001", "error_rule_ids": ["R006"]},
    )
    assert missed["pass"] is False

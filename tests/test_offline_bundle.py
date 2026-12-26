"""Static contract tests for the offline bundle artifacts."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _parse_pins(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip().rstrip("\\").strip()
        if not line or line.startswith("#") or line.startswith("--hash="):
            continue
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)$", line)
        if m:
            pins[m.group(1).lower()] = m.group(2)
    return pins


def test_hashed_lock_matches_requirements_lock() -> None:
    req_pins = _parse_pins(ROOT / "requirements.lock")
    hashed_path = ROOT / "offline" / "requirements.hashed.lock"
    hashed_pins = _parse_pins(hashed_path)
    assert hashed_pins == req_pins
    text = hashed_path.read_text(encoding="utf-8")
    hashes = re.findall(r"--hash=sha256:[0-9a-f]{64}", text)
    assert len(hashes) >= len(req_pins)


def test_base_image_lock_pinned_by_digest() -> None:
    base = (ROOT / "offline" / "base-image.lock").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"python:3\.11\.10-slim-bookworm@sha256:[0-9a-f]{64}", base)


def test_offline_dockerfile_and_workflow_contract() -> None:
    df = (ROOT / "Dockerfile.offline").read_text(encoding="utf-8")
    assert "--no-index" in df
    assert "--require-hashes" in df
    assert "HF_HUB_OFFLINE=1" in df
    assert "# syntax=" not in df
    smoke = (ROOT / "offline" / "run_offline_smoke.sh").read_text(encoding="utf-8")
    assert "docker cp " not in smoke
    assert "cat > /tmp/expected-syn-001.json" in smoke

    wf = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "offline.yml").read_text(encoding="utf-8")
    )
    assert wf["name"] == "offline-bundle"
    steps_text = "\n".join(str(s.get("run", "")) for s in wf["jobs"]["offline"]["steps"])
    assert "docker build --network none" in steps_text
    assert "run_offline_smoke.sh" in steps_text

    ast.parse((ROOT / "offline" / "offline_client.py").read_text(encoding="utf-8"))
    readme = (ROOT / "offline" / "README.md").read_text(encoding="utf-8").lower()
    assert "what this test proves" in readme
    assert "what this test does not prove" in readme
    assert "certified air-gapped" not in readme or "not" in readme

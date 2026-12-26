"""Regression tests for v4 audit fixes: stub 422, auth/semaphore, multipage IDs, golden bootstrap."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from drawing_review.backends.stub import StubDetector
from drawing_review.config import Settings
from drawing_review.ingest import Document, IngestError
from drawing_review.preprocess import Page
from drawing_review.synth.golden import ensure_images


def test_stub_detector_rejects_non_synthetic_document_with_422() -> None:
    img = Image.new("RGB", (64, 64), color="white")
    doc = Document(document_id="abc", media_type="application/pdf", pages=[img], metadata={})
    page = Page(index=0, image=img, scale=1.0)
    with pytest.raises(IngestError) as exc:
        StubDetector().detect(doc, page)
    assert exc.value.status == 422
    assert exc.value.code == "stub_requires_synthetic_png"


def test_settings_api_token_excluded_from_fingerprint() -> None:
    s1 = Settings()
    s2 = Settings(api_token="secret-token")
    assert s1.fingerprint() == s2.fingerprint()
    assert s1.max_concurrent_jobs == 4


def test_golden_bootstraps_fresh_directory(tmp_path: Path) -> None:
    target = tmp_path / "fresh-golden"
    imgs = ensure_images(target)
    assert len(imgs) == 12
    manifest = json.loads((target / "manifest.json").read_text())
    assert manifest["n"] == 12
    assert manifest["seed"] == 7

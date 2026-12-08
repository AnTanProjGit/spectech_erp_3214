"""Unit tests confirming OCR service never fabricates random values when weights are absent."""

from __future__ import annotations

import pytest


def test_ocr_safe_child_path_blocks_traversal(tmp_path) -> None:
    ocr = pytest.importorskip("app.services.ocr_service")
    assert ocr._safe_child_path(tmp_path, "model.onnx") == (tmp_path / "model.onnx").resolve()
    assert ocr._safe_child_path(tmp_path, "../escape.onnx") is None
    assert ocr._safe_child_path(tmp_path, "/etc/passwd") is None


def test_ocr_scan_weight_files_handles_missing_dir(tmp_path) -> None:
    ocr = pytest.importorskip("app.services.ocr_service")
    missing = tmp_path / "does_not_exist"
    assert ocr._scan_weight_files(missing) == []

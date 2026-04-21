"""
Test that ocr.py degrades gracefully when paddleocr is not installed.
"""
from __future__ import annotations

import builtins
import sys

import pytest

from kindle_capture.ocr import OCRUnavailableError, _get_ocr


@pytest.fixture(autouse=True)
def reset_ocr_cache():
    _get_ocr.cache_clear()
    yield
    _get_ocr.cache_clear()


def test_ocr_unavailable_when_paddleocr_missing(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "paddleocr":
            raise ImportError("No module named 'paddleocr'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    sys.modules.pop("paddleocr", None)

    with pytest.raises(OCRUnavailableError):
        _get_ocr()


def test_pipeline_records_empty_when_ocr_unavailable(monkeypatch, tmp_path):
    """When DOM is empty AND OCR is unavailable, page should be recorded as 'empty' not crash."""
    from contextlib import contextmanager

    from kindle_capture.capture import CapturedPage
    from kindle_capture.config import Settings
    from kindle_capture.dom_extractor import DomPage
    from kindle_capture.pipeline import run_capture

    s = Settings()
    object.__setattr__(s, "auth_dir", tmp_path / "auth")
    object.__setattr__(s, "data_dir", tmp_path / "data")
    object.__setattr__(s, "storage_state_file", tmp_path / "auth" / "storage_state.json")
    s.auth_dir.mkdir(parents=True)
    s.storage_state_file.write_text("{}", encoding="utf-8")

    class FakePage:
        def title(self):
            return "T"

        def goto(self, *_, **__):
            pass

        def wait_for_selector(self, *_, **__):
            pass

        def wait_for_timeout(self, *_, **__):
            pass

    class FakeSession:
        def new_page(self):
            return FakePage()

    @contextmanager
    def fake_session(_settings, headless):
        yield FakeSession()

    def fake_capture_pages(page, settings, images_dir, on_page=None):
        img = images_dir / "page_0001.png"
        img.write_bytes(b"x")
        cap = CapturedPage(index=1, image_path=img, location_text="loc", phash="h")
        if on_page:
            on_page(cap)
        yield cap

    monkeypatch.setattr("kindle_capture.pipeline.open_session", fake_session)
    monkeypatch.setattr("kindle_capture.pipeline.capture_pages", fake_capture_pages)
    monkeypatch.setattr(
        "kindle_capture.pipeline.extract_page",
        lambda *_: DomPage(text=None, is_vertical=False, has_canvas=True, source_frame=""),
    )

    def raise_unavailable(*_, **__):
        raise OCRUnavailableError("not installed")

    monkeypatch.setattr("kindle_capture.ocr.ocr_image", raise_unavailable)

    out = run_capture(s, asin="B0X", slug="no_ocr_book", headless=True)
    assert out.exists()
    import json

    meta = json.loads((s.data_dir / "no_ocr_book" / "meta.json").read_text(encoding="utf-8"))
    assert meta["pages"][0]["source"] == "empty"

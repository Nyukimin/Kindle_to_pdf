"""
Test pipeline.run_capture by patching out the browser session, capture loop,
DOM extractor and OCR. This is an integration test of the orchestration logic.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest

from kindle_capture.capture import CapturedPage
from kindle_capture.config import Settings
from kindle_capture.dom_extractor import DomPage
from kindle_capture.pipeline import BookAlreadyExistsError, run_capture


class FakePage:
    def __init__(self, title: str = "テスト書籍"):
        self._title = title

    def title(self):
        return self._title

    def goto(self, *_, **__):
        pass

    def wait_for_selector(self, *_, **__):
        pass

    def wait_for_timeout(self, *_, **__):
        pass


class FakeSession:
    def __init__(self):
        self._page = FakePage()

    def new_page(self):
        return self._page


@contextmanager
def _fake_open_session(_settings, headless):
    yield FakeSession()


def _make_captured(idx, image_path: Path):
    image_path.write_bytes(b"fake-image")
    return CapturedPage(index=idx, image_path=image_path, location_text=f"loc{idx}", phash=f"h{idx}")


def _capture_pages_factory(num_pages: int):
    def fake_capture_pages(page, settings, images_dir, on_page=None):
        for i in range(1, num_pages + 1):
            img = images_dir / f"page_{i:04d}.png"
            cap = _make_captured(i, img)
            if on_page:
                on_page(cap)
            yield cap

    return fake_capture_pages


def _build_settings(tmp_path: Path) -> Settings:
    s = Settings()
    object.__setattr__(s, "auth_dir", tmp_path / "auth")
    object.__setattr__(s, "data_dir", tmp_path / "data")
    object.__setattr__(s, "storage_state_file", tmp_path / "auth" / "storage_state.json")
    return s


@pytest.fixture
def settings_with_auth(tmp_path):
    s = _build_settings(tmp_path)
    s.auth_dir.mkdir(parents=True)
    s.storage_state_file.write_text("{}", encoding="utf-8")
    return s


class TestErrorPaths:
    def test_missing_auth_raises(self, tmp_path):
        s = _build_settings(tmp_path)
        with pytest.raises(RuntimeError, match="storage_state"):
            run_capture(s, asin="B0X", slug="x", headless=True)

    def test_existing_book_dir_raises(self, settings_with_auth):
        target = settings_with_auth.data_dir / "existing"
        target.mkdir(parents=True)
        with (
            patch("kindle_capture.pipeline.open_session", _fake_open_session),
            pytest.raises(BookAlreadyExistsError),
        ):
            run_capture(settings_with_auth, asin="B0X", slug="existing", headless=True)


class TestSuccessPath:
    def test_creates_full_output(self, settings_with_auth, monkeypatch):
        # All DOM hits, no OCR needed
        def fake_extract(_page, _selectors):
            return DomPage(text="本文", is_vertical=True, has_canvas=False, source_frame="x")

        monkeypatch.setattr("kindle_capture.pipeline.open_session", _fake_open_session)
        monkeypatch.setattr("kindle_capture.pipeline.capture_pages", _capture_pages_factory(3))
        monkeypatch.setattr("kindle_capture.pipeline.extract_page", fake_extract)

        out = run_capture(settings_with_auth, asin="B0XYZ", slug="my_book", headless=True)
        book_dir = settings_with_auth.data_dir / "my_book"

        assert out == book_dir / "book.md"
        assert out.exists()
        assert (book_dir / "meta.json").exists()
        assert (book_dir / "text" / "page_0001.md").exists()
        assert (book_dir / "text" / "page_0003.md").exists()

        meta = json.loads((book_dir / "meta.json").read_text(encoding="utf-8"))
        assert meta["asin"] == "B0XYZ"
        assert meta["slug"] == "my_book"
        assert meta["page_count"] == 3
        assert meta["is_vertical"] is True
        assert all(p["source"] == "dom" for p in meta["pages"])

    def test_ocr_fallback_when_dom_empty(self, settings_with_auth, monkeypatch):
        def fake_extract(_page, _selectors):
            return DomPage(text=None, is_vertical=False, has_canvas=True, source_frame="")

        def fake_ocr(image_path, vertical):
            return f"ocr from {image_path.name}"

        monkeypatch.setattr("kindle_capture.pipeline.open_session", _fake_open_session)
        monkeypatch.setattr("kindle_capture.pipeline.capture_pages", _capture_pages_factory(2))
        monkeypatch.setattr("kindle_capture.pipeline.extract_page", fake_extract)
        monkeypatch.setattr("kindle_capture.ocr.ocr_image", fake_ocr)

        run_capture(settings_with_auth, asin="B0X", slug="ocr_book", headless=True)
        book_dir = settings_with_auth.data_dir / "ocr_book"
        meta = json.loads((book_dir / "meta.json").read_text(encoding="utf-8"))
        assert all(p["source"] == "ocr" for p in meta["pages"])

        page1 = (book_dir / "text" / "page_0001.md").read_text(encoding="utf-8")
        assert "ocr from page_0001.png" in page1

    def test_auto_slug_from_title_when_omitted(self, settings_with_auth, monkeypatch):
        monkeypatch.setattr("kindle_capture.pipeline.open_session", _fake_open_session)
        monkeypatch.setattr("kindle_capture.pipeline.capture_pages", _capture_pages_factory(1))
        monkeypatch.setattr(
            "kindle_capture.pipeline.extract_page",
            lambda *_: DomPage(text="x", is_vertical=False, has_canvas=False, source_frame="x"),
        )
        run_capture(settings_with_auth, asin="B0X", slug=None, headless=True)
        # FakePage.title() returns "テスト書籍" -> slug "テスト書籍"
        assert (settings_with_auth.data_dir / "テスト書籍" / "book.md").exists()

    def test_book_md_contains_page_markers(self, settings_with_auth, monkeypatch):
        monkeypatch.setattr("kindle_capture.pipeline.open_session", _fake_open_session)
        monkeypatch.setattr("kindle_capture.pipeline.capture_pages", _capture_pages_factory(2))
        monkeypatch.setattr(
            "kindle_capture.pipeline.extract_page",
            lambda *_: DomPage(text="本文", is_vertical=False, has_canvas=False, source_frame="x"),
        )
        out = run_capture(settings_with_auth, asin="B0X", slug="markers", headless=True)
        body = out.read_text(encoding="utf-8")
        assert "<!-- page 0001 | source=dom -->" in body
        assert "<!-- page 0002 | source=dom -->" in body
        assert "本文" in body

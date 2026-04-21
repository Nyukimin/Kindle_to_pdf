"""
Test capture_pages with a fake Page that simulates page-turn behavior.

Strategy: each "page" of the book has (location_text, screenshot_bytes).
When PageDown is pressed we advance the cursor.
"""
from __future__ import annotations

from pathlib import Path

from kindle_capture.capture import capture_pages
from kindle_capture.config import Settings


class FakeKeyboard:
    def __init__(self, page):
        self._page = page

    def press(self, key: str):
        self._page._on_key(key)


class FakeLocator:
    def __init__(self, page, selector):
        self._page = page
        self._selector = selector

    @property
    def first(self):
        return self

    def count(self) -> int:
        return 1 if self._page._current_location() is not None else 0

    def inner_text(self, timeout: int = 0) -> str:
        loc = self._page._current_location()
        return loc or ""


class FakePage:
    """Simulates a Cloud Reader page with a deterministic sequence of pages."""

    def __init__(self, pages: list[tuple[str | None, bytes]]):
        self._pages = pages
        self._cursor = 0
        self.keyboard = FakeKeyboard(self)
        self.screenshot_calls: list[Path] = []

    def _current_location(self) -> str | None:
        if self._cursor >= len(self._pages):
            return self._pages[-1][0]
        return self._pages[self._cursor][0]

    def _current_screenshot(self) -> bytes:
        if self._cursor >= len(self._pages):
            return self._pages[-1][1]
        return self._pages[self._cursor][1]

    def _on_key(self, key: str):
        if key == "PageDown" and self._cursor < len(self._pages) - 1:
            self._cursor += 1

    def screenshot(self, path: str, full_page: bool = False) -> bytes:
        data = self._current_screenshot()
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        self.screenshot_calls.append(p)
        return data

    def locator(self, selector: str):
        return FakeLocator(self, selector)


def _png_bytes(seed: int) -> bytes:
    """Generate a real PNG (32x32) whose pixel content depends on seed."""
    from io import BytesIO

    from PIL import Image

    img = Image.new("RGB", (32, 32), color=(seed % 256, (seed * 7) % 256, (seed * 13) % 256))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _build_settings(tmp_path: Path) -> Settings:
    s = Settings()
    object.__setattr__(s, "page_turn_wait_ms", 0)
    object.__setattr__(s, "end_detect_repeat", 2)
    return s


class TestCapturePages:
    def test_yields_all_pages_until_terminal(self, tmp_path):
        # 3 distinct pages, then stuck on the same final page (location stops advancing)
        pages = [
            ("位置 1 / 100", _png_bytes(1)),
            ("位置 2 / 100", _png_bytes(2)),
            ("位置 3 / 100", _png_bytes(3)),
        ]
        page = FakePage(pages)
        settings = _build_settings(tmp_path)
        images_dir = tmp_path / "images"

        captured = list(capture_pages(page, settings, images_dir))
        # Pages 1, 2, 3, then 3 is observed twice more (locked state) -> stop after detect
        assert len(captured) >= 3
        # First three indices monotonically increasing
        assert captured[0].index == 1
        assert captured[1].index == 2
        assert captured[2].index == 3

    def test_writes_screenshot_per_page(self, tmp_path):
        pages = [("loc1", _png_bytes(1)), ("loc2", _png_bytes(2))]
        page = FakePage(pages)
        settings = _build_settings(tmp_path)
        images_dir = tmp_path / "images"

        list(capture_pages(page, settings, images_dir))

        files = sorted(images_dir.glob("*.png"))
        assert len(files) >= 2
        assert files[0].name == "page_0001.png"
        assert files[1].name == "page_0002.png"

    def test_phash_terminal_when_no_location(self, tmp_path):
        # location is None so we rely on phash; 3 identical screenshots → terminal
        same = _png_bytes(7)
        pages = [(None, same), (None, same), (None, same)]
        page = FakePage(pages)
        # We need cursor to never advance even on key press to keep returning same page
        page._on_key = lambda k: None  # type: ignore[assignment]
        settings = _build_settings(tmp_path)

        captured = list(capture_pages(page, settings, tmp_path / "images"))
        # repeat=2 means terminal triggers after 3 identical observations
        assert len(captured) == 3

    def test_on_page_callback_invoked(self, tmp_path):
        pages = [("loc1", _png_bytes(1)), ("loc2", _png_bytes(2))]
        page = FakePage(pages)
        settings = _build_settings(tmp_path)
        seen = []
        list(capture_pages(page, settings, tmp_path / "images", on_page=seen.append))
        assert len(seen) >= 2
        assert seen[0].index == 1

    def test_captured_page_has_phash_and_image_path(self, tmp_path):
        pages = [("loc1", _png_bytes(1))]
        page = FakePage(pages)
        settings = _build_settings(tmp_path)
        captured = list(capture_pages(page, settings, tmp_path / "images"))
        c0 = captured[0]
        assert c0.image_path.exists()
        assert c0.phash  # non-empty
        assert c0.location_text == "loc1"

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import imagehash
from PIL import Image
from playwright.sync_api import Page

from kindle_capture.config import Settings


@dataclass
class CapturedPage:
    index: int
    image_path: Path
    location_text: str | None
    phash: str


class TerminalDetector:
    """
    Decide when to stop the capture loop.

    Strategy:
    1. Track location indicator text. If it stops advancing for `repeat` consecutive
       turns, we are at the end.
    2. Fallback: pHash of the screenshot identical for `repeat` consecutive turns
       (location indicator may not exist on some books).
    """

    def __init__(self, repeat: int):
        self._repeat = repeat
        self._location_history: deque[str] = deque(maxlen=repeat + 1)
        self._phash_history: deque[str] = deque(maxlen=repeat + 1)

    def observe(self, location: str | None, phash: str) -> bool:
        if location:
            self._location_history.append(location)
            if (
                len(self._location_history) > self._repeat
                and len(set(self._location_history)) == 1
            ):
                return True

        self._phash_history.append(phash)
        return (
            len(self._phash_history) > self._repeat and len(set(self._phash_history)) == 1
        )


def _read_location(page: Page, selector: str) -> str | None:
    try:
        loc = page.locator(selector).first
        if loc.count() == 0:
            return None
        text = loc.inner_text(timeout=500).strip()
        return text or None
    except Exception:
        return None


def _take_screenshot(page: Page, dest: Path) -> bytes:
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = page.screenshot(path=str(dest), full_page=False)
    return data


def _phash_of(png_bytes: bytes) -> str:
    return str(imagehash.phash(Image.open(BytesIO(png_bytes))))


def capture_pages(
    page: Page,
    settings: Settings,
    images_dir: Path,
    on_page: Callable[[CapturedPage], None] | None = None,
) -> Iterator[CapturedPage]:
    """Yield each captured page until terminal detector fires."""
    detector = TerminalDetector(repeat=settings.end_detect_repeat)
    index = 1
    while True:
        image_path = images_dir / f"page_{index:04d}.png"
        png_bytes = _take_screenshot(page, image_path)
        location = _read_location(page, settings.selectors.location_indicator)
        phash = _phash_of(png_bytes)

        captured = CapturedPage(
            index=index, image_path=image_path, location_text=location, phash=phash
        )
        if on_page is not None:
            on_page(captured)
        yield captured

        if detector.observe(location, phash):
            return

        page.keyboard.press(settings.page_turn_key)
        time.sleep(settings.page_turn_wait_ms / 1000.0)
        index += 1

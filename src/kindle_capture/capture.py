from __future__ import annotations

import re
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
    """Detect when to stop: location or pHash unchanged for `repeat` consecutive turns."""

    def __init__(self, repeat: int, min_pages: int = 5):
        self._repeat = repeat
        self._min_pages = min_pages
        self._total = 0
        self._loc_hist: deque[str] = deque(maxlen=repeat + 1)
        self._hash_hist: deque[str] = deque(maxlen=repeat + 1)

    def observe(self, location: str | None, phash: str) -> bool:
        self._total += 1
        if self._total <= self._min_pages:
            if location:
                self._loc_hist.append(location)
            self._hash_hist.append(phash)
            return False

        if location:
            self._loc_hist.append(location)
            if len(self._loc_hist) > self._repeat and len(set(self._loc_hist)) == 1:
                return True

        self._hash_hist.append(phash)
        return len(self._hash_hist) > self._repeat and len(set(self._hash_hist)) == 1


# ---------------------------------------------------------------------------
# Location parsing
# ---------------------------------------------------------------------------

_PAGE_RE = re.compile(r"Page\s+(\d+)\s+of\s+(\d+)", re.IGNORECASE)
_LOCATION_RE = re.compile(r"Location\s+(\d+)\s+of\s+(\d+)", re.IGNORECASE)


def _parse_position(location: str | None) -> int | None:
    """Extract numeric position from 'Page X of Y' or 'Location X of Y'."""
    if not location:
        return None
    for pat in (_PAGE_RE, _LOCATION_RE):
        m = pat.search(location)
        if m:
            return int(m.group(1))
    return None


def _read_location(page: Page, selector: str) -> str | None:
    try:
        loc = page.locator(selector).first
        if loc.count() == 0:
            return None
        text = loc.inner_text(timeout=500).strip()
        return text or None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Page turn helpers
# ---------------------------------------------------------------------------

def _detect_forward_side(page: Page, settings: Settings) -> str:
    """Click right side, check if position advances. Returns "right" or "left"."""
    pos_before = _parse_position(_read_location(page, settings.selectors.location_indicator))

    vp = page.viewport_size or {"width": 1280, "height": 900}
    w, h = vp["width"], vp["height"]

    page.mouse.click(w - 50, h // 2)
    time.sleep(1.5)
    pos_after = _parse_position(_read_location(page, settings.selectors.location_indicator))

    if pos_before is not None and pos_after is not None and pos_after > pos_before:
        # Right = forward. Undo.
        page.mouse.click(50, h // 2)
        time.sleep(1.0)
        return "right"

    # Undo and assume left = forward (RTL / Japanese vertical)
    page.mouse.click(50, h // 2)
    time.sleep(1.0)

    # Verify left = forward
    page.mouse.click(50, h // 2)
    time.sleep(1.5)
    pos_left = _parse_position(_read_location(page, settings.selectors.location_indicator))
    if pos_before is not None and pos_left is not None and pos_left > pos_before:
        page.mouse.click(w - 50, h // 2)
        time.sleep(1.0)
        return "left"

    # Undo
    page.mouse.click(w - 50, h // 2)
    time.sleep(1.0)
    # Default fallback
    return "right"


def _turn_page(page: Page, forward_side: str, forward: bool = True) -> None:
    vp = page.viewport_size or {"width": 1280, "height": 900}
    w, h = vp["width"], vp["height"]
    if forward:
        x = (w - 50) if forward_side == "right" else 50
    else:
        x = 50 if forward_side == "right" else (w - 50)
    page.mouse.click(x, h // 2)


def _go_to_first_page(page: Page, forward_side: str) -> None:
    """Jump to position 0 via scrubber bar."""
    try:
        scrubber_max: int = page.evaluate(
            "document.querySelector('#kr-scrubber-bar')?.max ?? 0"
        )
        if not scrubber_max:
            return
        # For LTR (forward=right): page 1 = position 0
        # For RTL (forward=left):  page 1 = position max
        target_pos = scrubber_max if forward_side == "left" else 0
        page.evaluate(f"""() => {{
            const s = document.querySelector('#kr-scrubber-bar');
            s.value = {target_pos};
            s.dispatchEvent(new CustomEvent('ionChange', {{detail: {{value: {target_pos}}}}}));
        }}""")
        page.wait_for_timeout(2000)
    except Exception:
        pass


def _wait_for_render(page: Page, prev_src: str | None, timeout_ms: int = 3000) -> str | None:
    """Wait until the page image blob URL changes."""
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        try:
            el = page.query_selector(".kg-full-page-img img")
            if el:
                src = el.get_attribute("src") or ""
                if src and src != prev_src:
                    return src
        except Exception:
            pass
        time.sleep(0.15)
    return _get_img_src(page)


def _get_img_src(page: Page) -> str | None:
    try:
        el = page.query_selector(".kg-full-page-img img")
        return el.get_attribute("src") if el else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Screenshot / hash
# ---------------------------------------------------------------------------

def _take_screenshot(page: Page, dest: Path, content_selector: str) -> bytes:
    dest.parent.mkdir(parents=True, exist_ok=True)
    el = page.query_selector(content_selector)
    if el is not None:
        data = el.screenshot(path=str(dest))
    else:
        data = page.screenshot(path=str(dest), full_page=False)
    return data


def _phash_of(png_bytes: bytes) -> str:
    return str(imagehash.phash(Image.open(BytesIO(png_bytes))))


def _get_total_pages(page: Page, settings: Settings) -> int | None:
    """Extract total page count from 'Page X of Y' location indicator."""
    loc = _read_location(page, settings.selectors.location_indicator)
    if not loc:
        return None
    m = _PAGE_RE.search(loc)
    if m:
        return int(m.group(2))
    return None


def _advance_forward(page: Page, forward_side: str) -> None:
    """Press keyboard arrow to advance one page, fallback to click."""
    prev_src = _get_img_src(page)
    key = "ArrowLeft" if forward_side == "left" else "ArrowRight"
    page.keyboard.press(key)
    new_src = _wait_for_render(page, prev_src, timeout_ms=5000)

    if new_src == prev_src or new_src is None:
        # Arrow didn't work — fallback to click
        _turn_page(page, forward_side, forward=True)
        _wait_for_render(page, prev_src, timeout_ms=5000)

    time.sleep(0.5)


# ---------------------------------------------------------------------------
# Main capture loop
# ---------------------------------------------------------------------------

def capture_pages(
    page: Page,
    settings: Settings,
    images_dir: Path,
    on_page: Callable[[CapturedPage], None] | None = None,
    max_pages: int | None = None,
    start_page: int | None = None,
) -> Iterator[CapturedPage]:
    """Screenshot every page from first to last."""
    detector = TerminalDetector(repeat=settings.end_detect_repeat)

    forward_side = _detect_forward_side(page, settings)
    print(f"  [INFO] Forward direction: click {forward_side}")

    _go_to_first_page(page, forward_side)
    page.wait_for_timeout(1500)

    # Try to determine total page count (may show Location on cover page)
    total_pages = _get_total_pages(page, settings)
    is_page_based = total_pages is not None
    if is_page_based:
        print(f"  [INFO] Total pages: {total_pages}")

    # Skip to start_page if specified
    if start_page is not None and start_page > 1:
        for _ in range(start_page - 1):
            _advance_forward(page, forward_side)

    index = 1
    prev_page_num: int | None = None
    stuck_count = 0

    while True:
        # Read current page number before screenshot
        location = _read_location(page, settings.selectors.location_indicator)
        m_loc = _PAGE_RE.search(location or "") if location else None
        current_page_num = int(m_loc.group(1)) if m_loc else None

        # Dedup: skip if same page number as previous capture
        if current_page_num is not None and current_page_num == prev_page_num:
            # Same page — just advance without capturing
            _advance_forward(page, forward_side)
            stuck_count += 1
            if stuck_count > 5 and detector.observe(location, "stuck"):
                return
            continue

        stuck_count = 0

        # Take screenshot
        image_path = images_dir / f"page_{index:04d}.png"
        png_bytes = _take_screenshot(page, image_path, settings.selectors.renderer_ready)
        phash = _phash_of(png_bytes)
        prev_page_num = current_page_num

        captured = CapturedPage(
            index=index,
            image_path=image_path,
            location_text=location,
            phash=phash,
        )
        if on_page is not None:
            on_page(captured)
        yield captured
        index += 1

        # Stop conditions
        if max_pages is not None and (index - 1) >= max_pages:
            return

        # Check if we've reached the last page by page number
        if is_page_based and total_pages and current_page_num is not None and current_page_num >= total_pages:
                return

        # Terminal detector for non-page-based books
        if not is_page_based and detector.observe(location, phash):
            return

        # Check if we just transitioned to page mode
        if not is_page_based and location:
            m_check = _PAGE_RE.search(location)
            if m_check:
                is_page_based = True
                total_pages = int(m_check.group(2))
                print(f"  [INFO] Switched to page mode: {total_pages} pages")

        # Advance to next page
        _advance_forward(page, forward_side)

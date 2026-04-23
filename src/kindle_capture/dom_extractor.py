from __future__ import annotations

import contextlib
from dataclasses import dataclass

from playwright.sync_api import Page

from kindle_capture.config import Selectors


@dataclass(frozen=True)
class DomPage:
    text: str | None
    is_vertical: bool
    has_canvas: bool
    source_frame: str  # selector chain that succeeded


_EXTRACT_TEXT_JS = """
(root) => {
    if (!root) return null;
    const clone = root.cloneNode(true);
    clone.querySelectorAll('rt, rp').forEach(el => el.remove());
    const text = clone.innerText || '';
    return text.replace(/\\u00a0/g, ' ').trim();
}
"""

_VERTICAL_JS = """
(el) => {
    if (!el) return false;
    const cs = getComputedStyle(el);
    const wm = cs.writingMode || '';
    return wm.startsWith('vertical');
}
"""


def extract_page(page: Page, selectors: Selectors) -> DomPage:
    """Best-effort extract of current page text from Cloud Reader (Ionic SPA, no iframes)."""
    is_fixed_layout = False
    with contextlib.suppress(Exception):
        is_fixed_layout = page.locator(selectors.full_page_img).count() > 0

    # For fixed-layout (full-page image) books, there is no meaningful text in DOM.
    if is_fixed_layout:
        return DomPage(text=None, is_vertical=False, has_canvas=True, source_frame="full_page_img")

    # Try to extract text from content candidates
    for sel in selectors.text_content_candidates:
        try:
            handle = page.query_selector(sel)
            if handle is None:
                continue

            is_vertical = bool(page.evaluate(_VERTICAL_JS, handle))
            raw = page.evaluate(_EXTRACT_TEXT_JS, handle)
            text = raw if isinstance(raw, str) and raw.strip() else None
            if text:
                return DomPage(
                    text=text, is_vertical=is_vertical, has_canvas=False, source_frame=sel
                )
        except Exception:
            continue

    # Fallback: check vertical on body
    is_vertical = False
    try:
        body = page.query_selector("body")
        if body:
            is_vertical = bool(page.evaluate(_VERTICAL_JS, body))
    except Exception:
        pass

    return DomPage(text=None, is_vertical=is_vertical, has_canvas=is_fixed_layout, source_frame="")

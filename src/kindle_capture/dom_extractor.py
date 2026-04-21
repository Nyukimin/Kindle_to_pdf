from __future__ import annotations

from dataclasses import dataclass

from playwright.sync_api import Frame, Page

from kindle_capture.config import Selectors


@dataclass(frozen=True)
class DomPage:
    text: str | None
    is_vertical: bool
    has_canvas: bool
    source_frame: str  # selector chain that succeeded


_EXTRACT_JS = """
() => {
    const root = document.body;
    if (!root) return null;
    const clone = root.cloneNode(true);
    clone.querySelectorAll('rt, rp').forEach(el => el.remove());
    const text = clone.innerText || '';
    return text.replace(/\\u00a0/g, ' ').trim();
}
"""

_VERTICAL_JS = """
() => {
    const cs = getComputedStyle(document.body);
    const wm = cs.writingMode || '';
    return wm.startsWith('vertical');
}
"""

_CANVAS_JS = """
() => document.querySelectorAll('canvas').length > 0
"""


def _enter_reader_frames(page: Page, selectors: Selectors) -> tuple[Frame | None, str]:
    """Walk into nested iframes (reader_iframe -> content iframe). Returns (frame, used_selector)."""
    outer_frame: Frame | None = None
    try:
        handle = page.query_selector(selectors.reader_iframe)
        if handle is not None:
            outer_frame = handle.content_frame()
    except Exception:
        outer_frame = None

    if outer_frame is None:
        try:
            for handle in page.query_selector_all("iframe"):
                cf = handle.content_frame()
                if cf is not None:
                    outer_frame = cf
                    break
        except Exception:
            outer_frame = None

    if outer_frame is None:
        return None, ""

    for sel in selectors.content_iframe_candidates:
        try:
            inner_handle = outer_frame.query_selector(sel)
            if inner_handle is not None:
                inner = inner_handle.content_frame()
                if inner is not None:
                    return inner, f"{selectors.reader_iframe} >> {sel}"
        except Exception:
            continue

    return outer_frame, selectors.reader_iframe


def extract_page(page: Page, selectors: Selectors) -> DomPage:
    """Best-effort extract of current page text from Cloud Reader iframes."""
    frame, used = _enter_reader_frames(page, selectors)
    if frame is None:
        return DomPage(text=None, is_vertical=False, has_canvas=False, source_frame="")

    try:
        has_canvas = bool(frame.evaluate(_CANVAS_JS))
    except Exception:
        has_canvas = False

    try:
        is_vertical = bool(frame.evaluate(_VERTICAL_JS))
    except Exception:
        is_vertical = False

    text: str | None
    try:
        raw = frame.evaluate(_EXTRACT_JS)
        text = raw if isinstance(raw, str) and raw.strip() else None
    except Exception:
        text = None

    return DomPage(text=text, is_vertical=is_vertical, has_canvas=has_canvas, source_frame=used)

"""
Test dom_extractor with hand-built fake Playwright objects.
Fakes mirror the subset of the Playwright API the extractor actually uses:
    page.query_selector(sel) -> ElementHandle | None
    page.query_selector_all(sel) -> list[ElementHandle]
    ElementHandle.content_frame() -> Frame | None
    Frame.query_selector(sel) -> ElementHandle | None
    Frame.evaluate(js) -> Any
"""
from __future__ import annotations

from kindle_capture.config import Selectors
from kindle_capture.dom_extractor import extract_page


class FakeFrame:
    def __init__(self, *, text=None, vertical=False, has_canvas=False, raise_on=None, inner=None):
        self._text = text
        self._vertical = vertical
        self._has_canvas = has_canvas
        self._raise_on = raise_on or set()
        self._inner = inner

    def evaluate(self, js: str):
        if "writingMode" in js:
            if "writingMode" in self._raise_on:
                raise RuntimeError("eval failed")
            return self._vertical
        if "canvas" in js:
            if "canvas" in self._raise_on:
                raise RuntimeError("eval failed")
            return self._has_canvas
        if "innerText" in js:
            if "text" in self._raise_on:
                raise RuntimeError("eval failed")
            return self._text
        raise AssertionError(f"unexpected JS: {js[:80]}")

    def query_selector(self, selector: str):
        if self._inner is None:
            return None
        return FakeElementHandle(self._inner)


class FakeElementHandle:
    def __init__(self, frame: FakeFrame | None):
        self._frame = frame

    def content_frame(self) -> FakeFrame | None:
        return self._frame


class FakePage:
    def __init__(self, *, outer_frame=None, iframes=None):
        self._outer = outer_frame
        self._iframes = iframes if iframes is not None else []

    def query_selector(self, selector: str):
        if self._outer is None:
            return None
        return FakeElementHandle(self._outer)

    def query_selector_all(self, selector: str):
        return [FakeElementHandle(f) for f in self._iframes]


SELECTORS = Selectors()


class TestExtractPage:
    def test_returns_text_when_dom_present(self):
        outer = FakeFrame(text="本文テキスト", vertical=False, has_canvas=False)
        page = FakePage(outer_frame=outer)
        result = extract_page(page, SELECTORS)
        assert result.text == "本文テキスト"
        assert result.is_vertical is False
        assert result.has_canvas is False
        assert result.source_frame  # non-empty selector chain

    def test_detects_vertical_writing(self):
        outer = FakeFrame(text="縦書き本文", vertical=True)
        page = FakePage(outer_frame=outer)
        assert extract_page(page, SELECTORS).is_vertical is True

    def test_canvas_only_returns_no_text(self):
        outer = FakeFrame(text=None, has_canvas=True)
        page = FakePage(outer_frame=outer)
        result = extract_page(page, SELECTORS)
        assert result.text is None
        assert result.has_canvas is True

    def test_no_iframe_at_all_returns_empty_dom_page(self):
        page = FakePage(outer_frame=None, iframes=[])
        result = extract_page(page, SELECTORS)
        assert result.text is None
        assert result.has_canvas is False
        assert result.source_frame == ""

    def test_falls_back_to_first_iframe_when_named_selector_misses(self):
        fallback_frame = FakeFrame(text="fallback text")
        page = FakePage(outer_frame=None, iframes=[fallback_frame])
        result = extract_page(page, SELECTORS)
        assert result.text == "fallback text"

    def test_empty_string_text_treated_as_none(self):
        outer = FakeFrame(text="   ", has_canvas=False)
        page = FakePage(outer_frame=outer)
        assert extract_page(page, SELECTORS).text is None

    def test_eval_exception_yields_safe_defaults(self):
        outer = FakeFrame(text=None, raise_on={"writingMode", "canvas", "text"})
        page = FakePage(outer_frame=outer)
        result = extract_page(page, SELECTORS)
        assert result.text is None
        assert result.is_vertical is False
        assert result.has_canvas is False

    def test_descends_into_inner_iframe_when_present(self):
        inner = FakeFrame(text="inner content")
        outer = FakeFrame(text="outer (should not be used)", inner=inner)
        page = FakePage(outer_frame=outer)
        result = extract_page(page, SELECTORS)
        assert result.text == "inner content"
        assert ">>" in result.source_frame

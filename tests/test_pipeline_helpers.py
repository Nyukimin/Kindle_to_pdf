from kindle_capture.capture import CapturedPage
from kindle_capture.dom_extractor import DomPage
from kindle_capture.pipeline import _resolve_title, _slugify, _to_record


class TestSlugify:
    def test_simple_ascii(self):
        assert _slugify("My Book") == "My_Book"

    def test_collapses_whitespace(self):
        assert _slugify("  a   b   c  ") == "a_b_c"

    def test_strips_filesystem_unsafe_chars(self):
        assert _slugify('a/b\\c:d*e?f"g<h>i|j') == "abcdefghij"

    def test_truncates_to_80_chars(self):
        long = "x" * 200
        assert len(_slugify(long)) == 80

    def test_empty_returns_untitled(self):
        assert _slugify("") == "untitled"

    def test_only_unsafe_chars_returns_untitled(self):
        assert _slugify("///\\\\:::") == "untitled"

    def test_japanese_preserved(self):
        assert _slugify("吾輩は猫である") == "吾輩は猫である"


class TestResolveTitle:
    class _FakePage:
        def __init__(self, title):
            self._title = title

        def title(self):
            return self._title

    def test_returns_clean_title(self):
        assert _resolve_title(self._FakePage("吾輩は猫である")) == "吾輩は猫である"

    def test_strips_amazon_suffix(self):
        result = _resolve_title(self._FakePage("My Book - Amazon.co.jp"))
        assert result == "My Book"

    def test_empty_title_returns_untitled(self):
        assert _resolve_title(self._FakePage("")) == "untitled"

    def test_none_title_returns_untitled(self):
        assert _resolve_title(self._FakePage(None)) == "untitled"


class TestToRecord:
    def _captured(self, idx=1, location=None):
        from pathlib import Path
        return CapturedPage(index=idx, image_path=Path("dummy.png"), location_text=location, phash="h")

    def test_dom_text_takes_priority(self):
        cap = self._captured(1, "loc1")
        dom = DomPage(text="from dom", is_vertical=True, has_canvas=False, source_frame="x")
        rec = _to_record(cap, dom, ocr_text="from ocr")
        assert rec.source == "dom"
        assert rec.text == "from dom"
        assert rec.is_vertical is True
        assert rec.location == "loc1"

    def test_ocr_used_when_dom_empty(self):
        cap = self._captured(2)
        dom = DomPage(text=None, is_vertical=False, has_canvas=True, source_frame="")
        rec = _to_record(cap, dom, ocr_text="ocr text")
        assert rec.source == "ocr"
        assert rec.text == "ocr text"

    def test_empty_when_both_unavailable(self):
        cap = self._captured(3)
        dom = DomPage(text=None, is_vertical=False, has_canvas=True, source_frame="")
        rec = _to_record(cap, dom, ocr_text=None)
        assert rec.source == "empty"
        assert rec.text == ""

    def test_empty_string_dom_falls_back_to_ocr(self):
        cap = self._captured(4)
        dom = DomPage(text="", is_vertical=False, has_canvas=False, source_frame="")
        rec = _to_record(cap, dom, ocr_text="ocr fallback")
        assert rec.source == "ocr"

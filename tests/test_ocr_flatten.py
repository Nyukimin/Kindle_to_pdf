"""
PaddleOCR returns:
    [
      [  # one element per page (we always pass a single image -> single page)
        [box, (text, confidence)],
        ...
      ]
    ]
We test the flattener independently of PaddleOCR itself.
"""
from kindle_capture.ocr import _flatten_lines


def _entry(text, conf=0.9):
    return [[[0, 0], [1, 0], [1, 1], [0, 1]], (text, conf)]


class TestFlattenLines:
    def test_empty_outer_returns_empty_string(self):
        assert _flatten_lines([]) == ""

    def test_none_safe(self):
        assert _flatten_lines(None) == ""

    def test_empty_page_returns_empty(self):
        assert _flatten_lines([None]) == ""
        assert _flatten_lines([[]]) == ""

    def test_single_line(self):
        result = [[_entry("hello")]]
        assert _flatten_lines(result) == "hello"

    def test_multiple_lines_joined_by_newline(self):
        result = [[_entry("first"), _entry("second"), _entry("third")]]
        assert _flatten_lines(result) == "first\nsecond\nthird"

    def test_skips_malformed_entries(self):
        result = [[
            _entry("good1"),
            ["malformed"],
            _entry("good2"),
        ]]
        assert _flatten_lines(result) == "good1\ngood2"

    def test_skips_empty_text(self):
        result = [[_entry(""), _entry("kept")]]
        assert _flatten_lines(result) == "kept"

    def test_japanese_text_preserved(self):
        result = [[_entry("吾輩は猫である"), _entry("名前はまだ無い")]]
        assert _flatten_lines(result) == "吾輩は猫である\n名前はまだ無い"

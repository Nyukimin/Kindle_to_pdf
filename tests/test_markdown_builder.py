from kindle_capture.markdown_builder import PageRecord, write_book_md, write_page_md


def _rec(idx, text="", source="dom", vertical=False, location=None):
    return PageRecord(index=idx, text=text, source=source, location=location, is_vertical=vertical)


class TestWritePageMd:
    def test_writes_text_with_trailing_newline(self, tmp_book_dir):
        path = write_page_md(tmp_book_dir / "text", _rec(1, "hello"))
        assert path.read_text(encoding="utf-8") == "hello\n"

    def test_filename_zero_padded(self, tmp_book_dir):
        path = write_page_md(tmp_book_dir / "text", _rec(7, "x"))
        assert path.name == "page_0007.md"

    def test_empty_record_yields_empty_file(self, tmp_book_dir):
        path = write_page_md(tmp_book_dir / "text", _rec(2, ""))
        assert path.read_text(encoding="utf-8") == ""

    def test_creates_dir_if_missing(self, tmp_path):
        path = write_page_md(tmp_path / "new" / "text", _rec(1, "x"))
        assert path.exists()

    def test_strips_trailing_whitespace(self, tmp_book_dir):
        path = write_page_md(tmp_book_dir / "text", _rec(1, "x   \n\n  "))
        assert path.read_text(encoding="utf-8") == "x\n"


class TestWriteBookMd:
    def test_header_contains_metadata(self, tmp_book_dir):
        out = tmp_book_dir / "book.md"
        write_book_md(out, "My Book", "B0XXX", [_rec(1, "a")], is_vertical=True)
        content = out.read_text(encoding="utf-8")
        assert "# My Book" in content
        assert "ASIN: B0XXX" in content
        assert "総ページ数: 1" in content
        assert "縦書き: true" in content

    def test_source_breakdown_counts(self, tmp_book_dir):
        pages = [_rec(1, "a", "dom"), _rec(2, "b", "ocr"), _rec(3, "", "empty")]
        out = tmp_book_dir / "book.md"
        write_book_md(out, "T", "ASIN", pages, is_vertical=False)
        content = out.read_text(encoding="utf-8")
        assert "DOM 1" in content and "OCR 1" in content and "空 1" in content

    def test_page_markers_present_in_order(self, tmp_book_dir):
        pages = [_rec(1, "p1", "dom"), _rec(2, "p2", "ocr")]
        out = tmp_book_dir / "book.md"
        write_book_md(out, "T", "A", pages, is_vertical=False)
        content = out.read_text(encoding="utf-8")
        m1 = content.find("<!-- page 0001 | source=dom -->")
        m2 = content.find("<!-- page 0002 | source=ocr -->")
        assert 0 <= m1 < m2

    def test_empty_page_renders_placeholder(self, tmp_book_dir):
        pages = [_rec(1, "", "empty")]
        out = tmp_book_dir / "book.md"
        write_book_md(out, "T", "A", pages, is_vertical=False)
        assert "_(no text)_" in out.read_text(encoding="utf-8")

    def test_creates_parent_dir(self, tmp_path):
        out = tmp_path / "deep" / "book.md"
        write_book_md(out, "T", "A", [_rec(1, "x")], is_vertical=False)
        assert out.exists()

    def test_jst_timestamp_format(self, tmp_book_dir):
        out = tmp_book_dir / "book.md"
        write_book_md(out, "T", "A", [_rec(1, "x")], is_vertical=False)
        content = out.read_text(encoding="utf-8")
        import re

        assert re.search(r"取得日時: \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} JST", content)

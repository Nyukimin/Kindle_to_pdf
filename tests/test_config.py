
from kindle_capture.config import PROJECT_ROOT, Selectors, Settings, settings


class TestSettings:
    def test_project_root_is_repo_root(self):
        assert (PROJECT_ROOT / "pyproject.toml").exists()

    def test_default_paths_are_under_project_root(self):
        s = Settings()
        assert s.auth_dir == PROJECT_ROOT / "auth"
        assert s.data_dir == PROJECT_ROOT / "data"
        assert s.storage_state_file == PROJECT_ROOT / "auth" / "storage_state.json"

    def test_default_urls(self):
        s = Settings()
        assert s.cloud_reader_home == "https://read.amazon.co.jp/kindle-library"
        assert "{asin}" in s.cloud_reader_book_url

    def test_book_url_formatting(self):
        s = Settings()
        url = s.cloud_reader_book_url.format(asin="B0GTKCCXR4")
        assert url == "https://read.amazon.co.jp/?asin=B0GTKCCXR4"

    def test_default_capture_tunables(self):
        s = Settings()
        assert s.page_turn_key == "PageDown"
        assert s.page_turn_wait_ms > 0
        assert s.end_detect_repeat >= 2

    def test_settings_is_frozen(self):
        s = Settings()
        try:
            s.page_turn_key = "ArrowRight"  # type: ignore[misc]
        except Exception as exc:
            assert "frozen" in str(exc) or "cannot assign" in str(exc).lower()
        else:
            raise AssertionError("Settings should be immutable")

    def test_module_singleton_exists(self):
        assert isinstance(settings, Settings)


class TestSelectors:
    def test_iframe_selector_present(self):
        sel = Selectors()
        assert "KindleReaderIFrame" in sel.reader_iframe

    def test_content_iframe_candidates_is_tuple(self):
        sel = Selectors()
        assert isinstance(sel.content_iframe_candidates, tuple)
        assert len(sel.content_iframe_candidates) >= 1

    def test_text_layer_candidates_is_tuple(self):
        sel = Selectors()
        assert isinstance(sel.text_layer_candidates, tuple)

    def test_selectors_is_frozen(self):
        sel = Selectors()
        try:
            sel.reader_iframe = "x"  # type: ignore[misc]
        except Exception as exc:
            assert "frozen" in str(exc) or "cannot assign" in str(exc).lower()
        else:
            raise AssertionError("Selectors should be immutable")

from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Selectors:
    """Cloud Reader DOM selectors. Isolated here so they can be tuned without touching logic."""

    reader_iframe: str = "iframe#KindleReaderIFrame"
    content_iframe_candidates: tuple[str, ...] = (
        "iframe.kindleReader_iframeBookContent",
        "iframe[id^='KindleReaderBookContainer']",
    )
    location_indicator: str = "#kindleReader_footer_message, .kindleReader_footer .ui-locationIndicator"
    next_button: str = "#kindleReader_pageTurnAreaRight, .ui-icon-next"
    canvas_marker: str = "canvas"
    text_layer_candidates: tuple[str, ...] = (
        ".textLayer",
        "#kindleReader_pageTurnAreaText",
        "[id^='kindleReader_book']",
    )


@dataclass(frozen=True)
class Settings:
    project_root: Path = PROJECT_ROOT
    auth_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "auth")
    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "data")
    storage_state_file: Path = field(default_factory=lambda: PROJECT_ROOT / "auth" / "storage_state.json")
    cloud_reader_home: str = "https://read.amazon.co.jp/kindle-library"
    cloud_reader_book_url: str = "https://read.amazon.co.jp/?asin={asin}"
    page_turn_key: str = "PageDown"
    page_turn_wait_ms: int = 800
    end_detect_repeat: int = 2
    selectors: Selectors = field(default_factory=Selectors)


settings = Settings()

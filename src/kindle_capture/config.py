import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def slugify(text: str) -> str:
    """Convert text to a filesystem-safe name (preserves Japanese characters)."""
    text = re.sub(r"\s+", "_", text.strip())
    text = re.sub(r"[\\/:*?\"<>|]", "", text)
    return text[:80] or "untitled"


class OcrEngine(str, Enum):
    """OCR engine selection."""

    MANGA = "manga"  # manga-ocr: Japanese vertical/horizontal native support
    PADDLE = "paddle"  # PaddleOCR: general-purpose, rotates vertical text
    GPT4V = "gpt4v"  # GPT-4.1-mini vision: high accuracy, requires API key


class BookLayout(str, Enum):
    """Book layout type. Controls OCR behavior."""

    AUTO = "auto"  # DOM detection (default)
    VERTICAL = "vertical"  # Force vertical OCR (90deg rotation)
    HORIZONTAL = "horizontal"  # Force horizontal OCR
    IMAGE = "image"  # Screenshots only, skip OCR


@dataclass(frozen=True)
class Selectors:
    """Cloud Reader DOM selectors. Isolated here so they can be tuned without touching logic."""

    # New Ionic SPA structure (2025+). No iframes.
    renderer_ready: str = "#kr-renderer"
    location_indicator: str = "ion-title.footer-label.position"
    full_page_img: str = ".kg-full-page-img img"
    book_title: str = "div.fixed-book-title span"
    chevron_left: str = ".kr-chevron-container-left"
    text_content_candidates: tuple[str, ...] = (
        ".kg-view",
        "#kr-renderer",
    )


@dataclass(frozen=True)
class Settings:
    project_root: Path = PROJECT_ROOT
    auth_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "auth")
    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "data")
    storage_state_file: Path = field(default_factory=lambda: PROJECT_ROOT / "auth" / "storage_state.json")
    cloud_reader_home: str = "https://read.amazon.co.jp/kindle-library"
    cloud_reader_book_url: str = "https://read.amazon.co.jp/?asin={asin}"
    page_turn_key: str = "ArrowLeft"
    page_turn_wait_ms: int = 800
    end_detect_repeat: int = 3
    selectors: Selectors = field(default_factory=Selectors)


settings = Settings()

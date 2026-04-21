from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from playwright.sync_api import Page

from kindle_capture.browser import open_session
from kindle_capture.capture import CapturedPage, capture_pages
from kindle_capture.config import Settings
from kindle_capture.dom_extractor import DomPage, extract_page
from kindle_capture.markdown_builder import PageRecord, write_book_md, write_page_md


class BookAlreadyExistsError(RuntimeError):
    """Raised when target book directory already exists. Re-capture is a separate command."""


def _slugify(text: str) -> str:
    text = re.sub(r"\s+", "_", text.strip())
    text = re.sub(r"[\\/:*?\"<>|]", "", text)
    return text[:80] or "untitled"


def _resolve_title(page: Page) -> str:
    title = page.title() or ""
    title = re.sub(r"^Kindle\s*クラウド\s*リーダー[^|｜:：]*[|｜:：]?\s*", "", title)
    title = re.sub(r"\s*[-|｜]\s*Amazon.*$", "", title).strip()
    return title or "untitled"


def _navigate_to_book(page: Page, settings: Settings, asin: str) -> None:
    page.goto(settings.cloud_reader_book_url.format(asin=asin), wait_until="domcontentloaded")
    page.wait_for_selector(settings.selectors.reader_iframe, timeout=60_000)
    page.wait_for_timeout(2000)


@dataclass
class PageMeta:
    index: int
    image: str
    text_file: str
    source: str
    location: str | None
    is_vertical: bool
    has_canvas: bool
    phash: str


def _to_record(captured: CapturedPage, dom: DomPage, ocr_text: str | None) -> PageRecord:
    if dom.text:
        return PageRecord(
            index=captured.index,
            text=dom.text,
            source="dom",
            location=captured.location_text,
            is_vertical=dom.is_vertical,
        )
    if ocr_text:
        return PageRecord(
            index=captured.index,
            text=ocr_text,
            source="ocr",
            location=captured.location_text,
            is_vertical=dom.is_vertical,
        )
    return PageRecord(
        index=captured.index,
        text="",
        source="empty",
        location=captured.location_text,
        is_vertical=dom.is_vertical,
    )


def run_capture(
    settings: Settings,
    asin: str,
    slug: str | None,
    headless: bool,
) -> Path:
    if not settings.storage_state_file.exists():
        raise RuntimeError(
            f"storage_state not found at {settings.storage_state_file}. Run `kindle-capture login` first."
        )

    with open_session(settings, headless=headless) as session:
        page = session.new_page()
        _navigate_to_book(page, settings, asin)

        resolved_slug = slug or _slugify(_resolve_title(page))
        book_dir = settings.data_dir / resolved_slug
        if book_dir.exists():
            raise BookAlreadyExistsError(
                f"{book_dir} already exists. Re-capture is a separate command (not implemented)."
            )

        images_dir = book_dir / "images"
        text_dir = book_dir / "text"
        images_dir.mkdir(parents=True, exist_ok=True)
        text_dir.mkdir(parents=True, exist_ok=True)

        records: list[PageRecord] = []
        meta_pages: list[PageMeta] = []
        any_vertical = False

        ocr_warned = False
        for captured in capture_pages(page, settings, images_dir):
            dom = extract_page(page, settings.selectors)
            ocr_text: str | None = None
            if not dom.text:
                from kindle_capture import ocr as ocr_mod  # lazy import (heavy)

                try:
                    ocr_text = ocr_mod.ocr_image(captured.image_path, vertical=dom.is_vertical)
                    if not ocr_text.strip():
                        ocr_text = None
                except ocr_mod.OCRUnavailableError as exc:
                    if not ocr_warned:
                        print(f"[WARN] OCR unavailable: {exc}. Affected pages will be empty.")
                        ocr_warned = True
                    ocr_text = None

            record = _to_record(captured, dom, ocr_text)
            records.append(record)
            any_vertical = any_vertical or record.is_vertical

            text_path = write_page_md(text_dir, record)
            meta_pages.append(
                PageMeta(
                    index=captured.index,
                    image=str(captured.image_path.relative_to(book_dir)),
                    text_file=str(text_path.relative_to(book_dir)),
                    source=record.source,
                    location=record.location,
                    is_vertical=record.is_vertical,
                    has_canvas=dom.has_canvas,
                    phash=captured.phash,
                )
            )

        title = _resolve_title(page)
        book_md = write_book_md(
            book_dir / "book.md",
            title=title,
            asin=asin,
            pages=records,
            is_vertical=any_vertical,
        )
        meta = {
            "asin": asin,
            "slug": resolved_slug,
            "title": title,
            "is_vertical": any_vertical,
            "page_count": len(records),
            "pages": [asdict(p) for p in meta_pages],
        }
        (book_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return book_md

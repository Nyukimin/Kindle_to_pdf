from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from playwright.sync_api import Page

from kindle_capture.browser import open_session
from kindle_capture.capture import capture_pages
from kindle_capture.config import BookLayout, OcrEngine, Settings, slugify
from kindle_capture.markdown_builder import PageRecord, write_book_md


class BookAlreadyExistsError(RuntimeError):
    """Raised when target book directory already exists."""


def _normalize_title(raw: str) -> str:
    """Normalize Unicode whitespace and control characters in title."""
    # Replace various Unicode spaces with regular space
    normalized = re.sub(r"[\u2002\u2003\u2009\u200a\u00a0\u3000]+", " ", raw)
    return normalized.strip()


def _resolve_title(page: Page, selectors) -> str:
    """Extract book title from the Ionic SPA header, falling back to page.title()."""
    # Try the primary title selector
    try:
        el = page.query_selector(selectors.book_title)
        if el:
            title = _normalize_title(el.inner_text() or "")
            if title:
                return title
    except Exception:
        pass

    # Try waiting for it (sometimes title loads after content)
    try:
        page.wait_for_selector(selectors.book_title, timeout=5_000)
        el = page.query_selector(selectors.book_title)
        if el:
            title = _normalize_title(el.inner_text() or "")
            if title:
                return title
    except Exception:
        pass

    # Fallback: extract from page title
    title = page.title() or ""
    title = re.sub(r"^Kindle\s*Cloud\s*Reader\s*", "", title, flags=re.IGNORECASE).strip()
    title = re.sub(r"^Kindle\s*", "", title).strip()
    if title:
        return _normalize_title(title)

    # Try meta tag
    try:
        og_title = page.evaluate(
            "document.querySelector('meta[property=\"og:title\"]')?.content || ''"
        )
        if og_title and og_title.strip():
            return _normalize_title(og_title)
    except Exception:
        pass

    # Last resort: reflow books have title in iframe
    try:
        iframe_el = page.query_selector("iframe")
        if iframe_el:
            frame = iframe_el.content_frame()
            if frame:
                iframe_title = _normalize_title(frame.title() or "")
                if iframe_title:
                    return iframe_title
    except Exception:
        pass

    return "untitled"


def _navigate_to_book(page: Page, settings: Settings, asin: str) -> None:
    page.goto(settings.cloud_reader_book_url.format(asin=asin), wait_until="domcontentloaded")
    page.wait_for_selector(settings.selectors.renderer_ready, timeout=60_000)
    # Wait for content image to load (confirms book rendering started)
    try:
        page.wait_for_selector(settings.selectors.full_page_img, timeout=15_000)
    except Exception:
        pass
    page.wait_for_timeout(3000)
    # Switch to Single Column layout to avoid 2-page spreads
    _set_single_column(page)


def _set_single_column(page: Page) -> None:
    """Open Reader Settings and click Single Column if available."""
    try:
        btn = page.query_selector('[aria-label="Reader settings"]')
        if not btn:
            return
        btn.click()
        page.wait_for_timeout(1000)

        # Click "Single Column" (column-item--1)
        single = page.query_selector(".column-item--1")
        if single:
            single.click()
            page.wait_for_timeout(500)
            print("  [INFO] Switched to Single Column layout")

        # Close settings panel by clicking outside
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    except Exception:
        pass


@dataclass
class PageMeta:
    index: int
    image: str
    location: str | None
    phash: str


# ---------------------------------------------------------------------------
# Step 1: capture (screenshots only)
# ---------------------------------------------------------------------------

def _capture_book(
    page: Page,
    settings: Settings,
    asin: str,
    slug: str | None,
    max_pages: int | None = None,
    start_page: int | None = None,
) -> Path:
    """Capture page screenshots using an existing Page. Returns book_dir."""
    _navigate_to_book(page, settings, asin)

    title = _resolve_title(page, settings.selectors)
    resolved_slug = slug or slugify(title)
    book_dir = settings.data_dir / resolved_slug
    if book_dir.exists():
        # Check if same ASIN — if so, truly already done
        existing_meta = book_dir / "meta.json"
        if existing_meta.exists():
            existing = json.loads(existing_meta.read_text(encoding="utf-8"))
            if existing.get("asin") == asin:
                raise BookAlreadyExistsError(f"{book_dir} already exists.")
        # Different ASIN with same title slug — append ASIN to disambiguate
        resolved_slug = f"{resolved_slug}_{asin}"
        book_dir = settings.data_dir / resolved_slug
        if book_dir.exists():
            raise BookAlreadyExistsError(f"{book_dir} already exists.")

    images_dir = book_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    meta_pages: list[PageMeta] = []

    for captured in capture_pages(page, settings, images_dir, max_pages=max_pages, start_page=start_page):
        loc_raw = captured.location_text or "-"
        loc_display = loc_raw.encode("ascii", "replace").decode()
        print(f"  [{captured.index:4d}] {loc_display}")

        meta_pages.append(
            PageMeta(
                index=captured.index,
                image=str(captured.image_path.relative_to(book_dir)),
                location=captured.location_text,
                phash=captured.phash,
            )
        )

    meta = {
        "asin": asin,
        "slug": resolved_slug,
        "title": title,
        "page_count": len(meta_pages),
        "pages": [asdict(p) for p in meta_pages],
    }
    meta_path = book_dir / "meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return book_dir


def run_capture(
    settings: Settings,
    asin: str,
    slug: str | None,
    headless: bool,
    max_pages: int | None = None,
    start_page: int | None = None,
) -> Path:
    """Capture page screenshots and save meta.json. No OCR."""
    if not settings.storage_state_file.exists():
        raise RuntimeError(
            f"storage_state not found at {settings.storage_state_file}. Run `kindle-capture login` first."
        )

    with open_session(settings, headless=headless) as session:
        page = session.new_page()
        return _capture_book(page, settings, asin, slug, max_pages, start_page)


# ---------------------------------------------------------------------------
# Step 2: ocr (OCR + book.md generation)
# ---------------------------------------------------------------------------

def run_ocr(
    book_dir: Path,
    layout: BookLayout = BookLayout.VERTICAL,
    ocr_engine: OcrEngine = OcrEngine.MANGA,
) -> Path:
    """Run OCR on captured images and generate book.md."""
    meta_path = book_dir / "meta.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"meta.json not found in {book_dir}. Run `capture` first.")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    is_vertical = layout in (BookLayout.VERTICAL, BookLayout.AUTO)

    from kindle_capture import ocr as ocr_mod

    ocr_dir = book_dir / "ocr"
    ocr_dir.mkdir(parents=True, exist_ok=True)

    records: list[PageRecord] = []
    total = len(meta["pages"])

    for i, page_meta in enumerate(meta["pages"]):
        image_path = book_dir / page_meta["image"]
        idx = page_meta["index"]
        location = page_meta.get("location")

        # OCR all pages unconditionally (text/ clipboard results are independent)
        text: str | None = None
        if layout != BookLayout.IMAGE:
            try:
                ocr_result = ocr_mod.ocr_image(image_path, vertical=is_vertical, engine=ocr_engine)
                if ocr_result and ocr_result.strip():
                    text = ocr_result
            except ocr_mod.OCRUnavailableError as exc:
                if i == 0:
                    print(f"[WARN] OCR unavailable: {exc}")
        source = "ocr" if text else "empty"

        # Save OCR result as plain text
        ocr_txt_path = ocr_dir / f"page_{idx:04d}.txt"
        ocr_txt_path.write_text(text or "", encoding="utf-8")

        record = PageRecord(
            index=idx,
            text=text or "",
            source=source,
            location=location,
            is_vertical=is_vertical,
        )
        records.append(record)

        loc_display = (location or "-").encode("ascii", "replace").decode()
        print(f"  [{idx:4d}] ({i + 1}/{total}) {loc_display} | {source}")

    title = meta.get("title", "untitled")
    asin = meta.get("asin", "")
    md_filename = slugify(title) + ".md"
    book_md = write_book_md(
        book_dir / md_filename,
        title=title,
        asin=asin,
        pages=records,
        is_vertical=is_vertical,
    )

    # Update meta.json with OCR results
    meta["layout"] = layout.value
    meta["ocr_engine"] = ocr_engine.value
    meta["is_vertical"] = is_vertical
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    return book_md


# ---------------------------------------------------------------------------
# Photo book detection
# ---------------------------------------------------------------------------

_PHOTO_TEXT_THRESHOLD = 20  # chars — below this a page is considered "no text"


def is_photo_book(
    book_dir: Path,
    ocr_engine: OcrEngine = OcrEngine.GPT4V,
) -> bool:
    """Sample 3 interior pages with OCR. If <= 1 has meaningful text, it's a photo book."""
    from kindle_capture import ocr as ocr_mod

    meta_path = book_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    pages = meta["pages"]
    total = len(pages)
    if total == 0:
        return True

    # Sample at 25%, 50%, 75% of page range (interior pages)
    sample_indices = sorted({
        max(0, total // 4),
        total // 2,
        min(total - 1, total * 3 // 4),
    })

    text_count = 0
    for si in sample_indices:
        image_path = book_dir / pages[si]["image"]
        try:
            result = ocr_mod.ocr_image(image_path, vertical=True, engine=ocr_engine)
            if result and len(result.strip()) > _PHOTO_TEXT_THRESHOLD:
                text_count += 1
        except Exception:
            pass

    is_photo = text_count <= 1
    kind = "photo" if is_photo else "text"
    print(f"  [INFO] Sampled {len(sample_indices)} pages: {text_count} with text -> {kind} book")
    return is_photo


# ---------------------------------------------------------------------------
# Batch processing
# ---------------------------------------------------------------------------

def _find_captured_asins(data_dir: Path) -> set[str]:
    """Scan existing book directories for already-captured ASINs."""
    known: set[str] = set()
    if not data_dir.is_dir():
        return known
    for meta_path in data_dir.glob("*/meta.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            asin = meta.get("asin", "")
            if asin:
                known.add(asin)
        except Exception:
            pass
    return known


@dataclass
class BatchResult:
    asin: str
    title: str
    status: str  # "ok" | "skipped" | "error"
    is_photo: bool
    error: str | None = None


def run_batch(
    settings: Settings,
    book_list_path: Path,
    headless: bool,
    ocr_engine: OcrEngine = OcrEngine.GPT4V,
) -> list[BatchResult]:
    """Process all ASINs in book_list_path: capture -> detect photo -> OCR -> PDF."""
    from kindle_capture.pdf_builder import build_pdf

    if not settings.storage_state_file.exists():
        raise RuntimeError(
            f"storage_state not found at {settings.storage_state_file}. Run `kindle-capture login` first."
        )

    # Read ASIN list
    raw = book_list_path.read_text(encoding="utf-8")
    asins = [line.strip() for line in raw.splitlines() if line.strip()]
    if not asins:
        print("[WARN] No ASINs found in book list")
        return []

    # Find already-captured ASINs
    captured_asins = _find_captured_asins(settings.data_dir)

    results: list[BatchResult] = []
    total = len(asins)

    # Phase 1: Capture all books (single browser session)
    captured_dirs: dict[str, Path] = {}  # asin -> book_dir
    print(f"=== Phase 1: Capture ({total} books) ===")

    with open_session(settings, headless=headless) as session:
        for i, asin in enumerate(asins):
            label = f"[{i + 1}/{total}] {asin}"

            if asin in captured_asins:
                # Find existing directory
                for meta_path in settings.data_dir.glob("*/meta.json"):
                    try:
                        meta = json.loads(meta_path.read_text(encoding="utf-8"))
                        if meta.get("asin") == asin:
                            captured_dirs[asin] = meta_path.parent
                            break
                    except Exception:
                        pass
                print(f"{label} [SKIP] already captured")
                continue

            print(f"{label} capturing...")
            page = session.new_page()
            try:
                book_dir = _capture_book(page, settings, asin, slug=None)
                captured_dirs[asin] = book_dir
                captured_asins.add(asin)
                title = json.loads((book_dir / "meta.json").read_text(encoding="utf-8")).get("title", "")
                print(f"{label} [OK] {title} ({book_dir.name})")
            except BookAlreadyExistsError as exc:
                # Register existing directory so Phase 2 can process it
                for meta_path in settings.data_dir.glob("*/meta.json"):
                    try:
                        meta = json.loads(meta_path.read_text(encoding="utf-8"))
                        if meta.get("asin") == asin:
                            captured_dirs[asin] = meta_path.parent
                            break
                    except Exception:
                        pass
                captured_asins.add(asin)
                print(f"{label} [SKIP] {exc}")
            except Exception as exc:
                print(f"{label} [NG] capture failed: {exc}")
                results.append(BatchResult(asin=asin, title="", status="error", is_photo=False, error=str(exc)))
            finally:
                page.close()

    # Phase 2: PDF -> Photo detection -> OCR
    print("\n=== Phase 2: PDF + OCR ===")

    for i, asin in enumerate(asins):
        book_dir = captured_dirs.get(asin)
        if book_dir is None:
            continue  # already logged error in phase 1

        meta_path = book_dir / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        title = meta.get("title", "untitled")
        label = f"[{i + 1}/{total}] {asin} {title}"

        # Check if OCR and PDF already done
        slug_name = slugify(title)
        pdf_path = book_dir / (slug_name + ".pdf")
        if pdf_path.exists():
            print(f"{label} [SKIP] PDF already exists")
            results.append(BatchResult(asin=asin, title=title, status="skipped", is_photo=False))
            continue

        try:
            # Step 2: PDF (always, from raw images)
            print(f"{label} generating PDF...")
            pdf_out = build_pdf(book_dir)
            print(f"{label} [OK] {pdf_out.name}")

            # Step 3: Detect photo book, then OCR if text book
            print(f"{label} detecting book type...")
            photo = is_photo_book(book_dir, ocr_engine=ocr_engine)

            # Update meta.json with photo detection
            meta["is_photo_book"] = photo
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

            if photo:
                print(f"{label} [INFO] photo book - skipping OCR")
            else:
                print(f"{label} running OCR...")
                run_ocr(book_dir, layout=BookLayout.VERTICAL, ocr_engine=ocr_engine)

            results.append(BatchResult(asin=asin, title=title, status="ok", is_photo=photo))

        except Exception as exc:
            print(f"{label} [NG] {exc}")
            results.append(BatchResult(asin=asin, title=title, status="error", is_photo=False, error=str(exc)))

    return results

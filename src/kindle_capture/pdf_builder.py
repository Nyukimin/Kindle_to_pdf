from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from kindle_capture.config import slugify


def build_pdf(book_dir: Path, out_path: Path | None = None) -> Path:
    """Combine page images into a single PDF file."""
    images_dir = book_dir / "images"
    if not images_dir.is_dir():
        raise FileNotFoundError(f"images directory not found: {images_dir}")

    png_files = sorted(images_dir.glob("page_*.png"))
    if not png_files:
        raise FileNotFoundError(f"No page images found in {images_dir}")

    if out_path is None:
        # Derive filename from book title in meta.json
        meta_path = book_dir / "meta.json"
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            title = meta.get("title", "")
            pdf_name = slugify(title) + ".pdf" if title else "book.pdf"
        else:
            pdf_name = "book.pdf"
        dest = book_dir / pdf_name
    else:
        dest = out_path

    pages: list[Image.Image] = []
    for p in png_files:
        img = Image.open(p).convert("RGB")
        pages.append(img)

    pages[0].save(dest, save_all=True, append_images=pages[1:], resolution=150.0)

    for img in pages:
        img.close()

    return dest

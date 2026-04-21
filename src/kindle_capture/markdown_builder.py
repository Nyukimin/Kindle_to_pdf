from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))


@dataclass(frozen=True)
class PageRecord:
    index: int
    text: str
    source: str  # "dom" | "ocr" | "empty"
    location: str | None
    is_vertical: bool


def write_page_md(text_dir: Path, record: PageRecord) -> Path:
    text_dir.mkdir(parents=True, exist_ok=True)
    path = text_dir / f"page_{record.index:04d}.md"
    body = record.text.rstrip() + "\n" if record.text else ""
    path.write_text(body, encoding="utf-8")
    return path


def write_book_md(
    out_path: Path,
    title: str,
    asin: str,
    pages: list[PageRecord],
    is_vertical: bool,
) -> Path:
    dom_count = sum(1 for p in pages if p.source == "dom")
    ocr_count = sum(1 for p in pages if p.source == "ocr")
    empty_count = sum(1 for p in pages if p.source == "empty")
    captured_at = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")

    header = (
        f"# {title}\n\n"
        f"- ASIN: {asin}\n"
        f"- 取得日時: {captured_at}\n"
        f"- 総ページ数: {len(pages)}\n"
        f"- 取得方式内訳: DOM {dom_count} / OCR {ocr_count} / 空 {empty_count}\n"
        f"- 縦書き: {str(is_vertical).lower()}\n\n"
        "---\n\n"
    )

    parts = [header]
    for p in pages:
        parts.append(f"<!-- page {p.index:04d} | source={p.source} -->\n")
        if p.text:
            parts.append(p.text.rstrip() + "\n\n")
        else:
            parts.append("_(no text)_\n\n")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("".join(parts), encoding="utf-8")
    return out_path

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated

import typer

from kindle_capture.browser import run_login_flow
from kindle_capture.config import BookLayout, OcrEngine, Settings
from kindle_capture.config import settings as default_settings
from kindle_capture.pipeline import BookAlreadyExistsError, run_batch, run_capture, run_ocr

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.command()
def login() -> None:
    """Open Cloud Reader; sign in manually; storage state is saved on success."""
    path = run_login_flow(default_settings)
    typer.echo(f"[OK] storage_state saved: {path}")


@app.command()
def capture(
    asin: Annotated[str, typer.Argument(help="Amazon ASIN, e.g. B0GTKCCXR4")],
    slug: Annotated[
        str | None,
        typer.Option("--slug", "-s", help="Output directory name. Auto-derived from title if omitted."),
    ] = None,
    headless: Annotated[bool, typer.Option("--headless/--headed")] = False,
    max_pages: Annotated[
        int | None,
        typer.Option("--max-pages", "-n", help="Stop after N pages (for testing)."),
    ] = None,
    start_page: Annotated[
        int | None,
        typer.Option("--start-page", "-p", help="Navigate to this page before capturing."),
    ] = None,
) -> None:
    """Capture page screenshots (no OCR). Run `ocr` afterwards."""
    try:
        out = run_capture(
            default_settings,
            asin=asin,
            slug=slug,
            headless=headless,
            max_pages=max_pages,
            start_page=start_page,
        )
    except BookAlreadyExistsError as exc:
        typer.echo(f"[NG] {exc}", err=True)
        raise typer.Exit(code=2) from exc
    except Exception as exc:
        typer.echo(f"[NG] capture failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"[OK] captured: {out}")


@app.command()
def ocr(
    slug: Annotated[str, typer.Argument(help="Book slug (directory name under data/)")],
    layout: Annotated[
        BookLayout,
        typer.Option("--layout", "-l", help="vertical / horizontal / image"),
    ] = BookLayout.VERTICAL,
    ocr_engine: Annotated[
        OcrEngine,
        typer.Option("--ocr", help="OCR engine: manga (default) / paddle"),
    ] = OcrEngine.MANGA,
) -> None:
    """Run OCR on captured images and generate book.md."""
    book_dir = default_settings.data_dir / slug
    if not book_dir.is_dir():
        typer.echo(f"[NG] directory not found: {book_dir}", err=True)
        raise typer.Exit(code=1)
    try:
        out = run_ocr(book_dir, layout=layout, ocr_engine=ocr_engine)
    except Exception as exc:
        typer.echo(f"[NG] OCR failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"[OK] book.md written: {out}")


@app.command()
def pdf(
    slug: Annotated[str, typer.Argument(help="Book slug (directory name under data/)")],
) -> None:
    """Generate PDF from captured page images."""
    from kindle_capture.pdf_builder import build_pdf

    book_dir = default_settings.data_dir / slug
    if not book_dir.is_dir():
        typer.echo(f"[NG] directory not found: {book_dir}", err=True)
        raise typer.Exit(code=1)
    try:
        out = build_pdf(book_dir)
    except Exception as exc:
        typer.echo(f"[NG] PDF generation failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"[OK] PDF written: {out}")


@app.command()
def batch(
    book_list: Annotated[
        Path | None,
        typer.Option("--list", "-l", help="Path to ASIN list file. Default: data/BookList.txt"),
    ] = None,
    headless: Annotated[bool, typer.Option("--headless/--headed")] = False,
    ocr_engine: Annotated[
        OcrEngine,
        typer.Option("--ocr", help="OCR engine for text books: manga / paddle / gpt4v"),
    ] = OcrEngine.GPT4V,
) -> None:
    """Batch process: capture all books, detect photo books, OCR text books, generate PDFs."""
    list_path = book_list or (default_settings.data_dir / "BookList.txt")
    if not list_path.exists():
        typer.echo(f"[NG] book list not found: {list_path}", err=True)
        raise typer.Exit(code=1)

    try:
        results = run_batch(
            default_settings,
            book_list_path=list_path,
            headless=headless,
            ocr_engine=ocr_engine,
        )
    except Exception as exc:
        typer.echo(f"[NG] batch failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Print summary
    ok = sum(1 for r in results if r.status == "ok")
    skipped = sum(1 for r in results if r.status == "skipped")
    errors = sum(1 for r in results if r.status == "error")
    photos = sum(1 for r in results if r.is_photo)
    typer.echo("\n=== Summary ===")
    typer.echo(f"  OK: {ok}  Skipped: {skipped}  Errors: {errors}  Photo books: {photos}")

    for r in results:
        if r.status == "error":
            typer.echo(f"  [NG] {r.asin}: {r.error}")


@app.command()
def info() -> None:
    """Print resolved settings (sanity check)."""
    s: Settings = default_settings
    typer.echo(f"project_root         : {s.project_root}")
    typer.echo(f"auth_dir             : {s.auth_dir}")
    typer.echo(f"data_dir             : {s.data_dir}")
    typer.echo(f"storage_state_file   : {s.storage_state_file}")
    typer.echo(f"cloud_reader_home    : {s.cloud_reader_home}")
    typer.echo(f"page_turn_key        : {s.page_turn_key}")


def main() -> None:
    # Force UTF-8 output on Windows to avoid cp932 encoding errors
    if sys.platform == "win32":
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    sys.exit(app() or 0)


if __name__ == "__main__":
    main()

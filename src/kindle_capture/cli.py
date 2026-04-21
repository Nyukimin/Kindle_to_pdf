from __future__ import annotations

import sys
from typing import Annotated

import typer

from kindle_capture.browser import run_login_flow
from kindle_capture.config import Settings
from kindle_capture.config import settings as default_settings
from kindle_capture.pipeline import BookAlreadyExistsError, run_capture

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
) -> None:
    """Capture all pages of a book and emit Markdown."""
    try:
        out = run_capture(default_settings, asin=asin, slug=slug, headless=headless)
    except BookAlreadyExistsError as exc:
        typer.echo(f"[NG] {exc}", err=True)
        raise typer.Exit(code=2) from exc
    except Exception as exc:
        typer.echo(f"[NG] capture failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"[OK] book.md written: {out}")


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
    sys.exit(app() or 0)


if __name__ == "__main__":
    main()

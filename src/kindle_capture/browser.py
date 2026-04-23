from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

from kindle_capture.config import Settings


class BrowserSession:
    """Thin wrapper around Playwright lifecycle for Cloud Reader."""

    def __init__(self, settings: Settings, headless: bool):
        self._settings = settings
        self._headless = headless
        self._pw = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None

    def __enter__(self) -> BrowserSession:
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=self._headless)
        storage_state = (
            str(self._settings.storage_state_file)
            if self._settings.storage_state_file.exists()
            else None
        )
        self._context = self._browser.new_context(
            storage_state=storage_state,
            viewport={"width": 700, "height": 900},
            locale="ja-JP",
            permissions=["clipboard-read", "clipboard-write"],
        )
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._context is not None:
            self._context.close()
        if self._browser is not None:
            self._browser.close()
        if self._pw is not None:
            self._pw.stop()

    @property
    def context(self) -> BrowserContext:
        assert self._context is not None, "BrowserSession not entered"
        return self._context

    def new_page(self) -> Page:
        return self.context.new_page()

    def save_storage_state(self, path: Path | None = None) -> Path:
        target = path or self._settings.storage_state_file
        target.parent.mkdir(parents=True, exist_ok=True)
        self.context.storage_state(path=str(target))
        return target


@contextmanager
def open_session(settings: Settings, headless: bool) -> Iterator[BrowserSession]:
    with BrowserSession(settings, headless=headless) as session:
        yield session


def run_login_flow(settings: Settings) -> Path:
    """
    Open Cloud Reader headed; user logs in manually; we wait until the library page is reached,
    then persist the storage state.

    NOTE: Cloud Reader keeps long-polling connections open on the library page,
    so `networkidle` is never reached. We only wait for the URL transition
    (which implies authenticated cookies are set) and save immediately.
    """
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    with BrowserSession(settings, headless=False) as session:
        page = session.new_page()
        page.goto(settings.cloud_reader_home, wait_until="domcontentloaded")

        page.wait_for_url("**/kindle-library**", timeout=10 * 60 * 1000)

        # Best-effort settle: wait for DOM ready, but don't fail if it doesn't fire fast.
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10_000)
        except PlaywrightTimeoutError:
            pass

        return session.save_storage_state()

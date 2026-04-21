"""Shared fixtures and stubs.

Heavy deps (paddleocr, playwright) are stubbed at import time so unit tests can
run without the full toolchain installed.
"""
from __future__ import annotations

import sys
import types

import pytest


def _ensure_stub(name: str, attrs: dict | None = None) -> types.ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    mod = types.ModuleType(name)
    for k, v in (attrs or {}).items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


# Stub playwright.sync_api before any project module imports it.
def _install_playwright_stubs() -> None:
    if "playwright" in sys.modules:
        return
    _ensure_stub("playwright")
    sync_api = _ensure_stub("playwright.sync_api")

    class _Stub:
        pass

    sync_api.Browser = _Stub
    sync_api.BrowserContext = _Stub
    sync_api.Page = _Stub
    sync_api.Frame = _Stub

    def _sync_playwright():
        raise RuntimeError("playwright not installed in test env (stub)")

    sync_api.sync_playwright = _sync_playwright


def _install_paddleocr_stub() -> None:
    if "paddleocr" in sys.modules:
        return
    mod = _ensure_stub("paddleocr")

    class PaddleOCR:
        def __init__(self, *_, **__):
            raise RuntimeError("paddleocr not installed in test env (stub)")

    mod.PaddleOCR = PaddleOCR


_install_playwright_stubs()
_install_paddleocr_stub()


@pytest.fixture
def tmp_book_dir(tmp_path):
    book = tmp_path / "book"
    (book / "images").mkdir(parents=True)
    (book / "text").mkdir(parents=True)
    return book

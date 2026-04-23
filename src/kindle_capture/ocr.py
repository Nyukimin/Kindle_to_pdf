from __future__ import annotations

import base64
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from kindle_capture.config import OcrEngine


class OCRUnavailableError(RuntimeError):
    """Raised when the requested OCR engine is not installed."""


# ---------------------------------------------------------------------------
# manga-ocr (recognition only — needs cropped text-line images)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _get_manga_ocr() -> Any:
    try:
        from manga_ocr import MangaOcr
    except ImportError as exc:
        raise OCRUnavailableError(
            "manga-ocr is not installed. Install with: pip install -e \".[manga-ocr]\""
        ) from exc
    return MangaOcr()


# ---------------------------------------------------------------------------
# PaddleOCR (detection + recognition, or detection only)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _get_paddle_ocr() -> Any:
    try:
        from paddleocr import PaddleOCR
    except ImportError as exc:
        raise OCRUnavailableError(
            "paddleocr is not installed. Install with: pip install -e \".[paddle-ocr]\""
        ) from exc

    # Avoid OpenMP duplicate library crash on Windows
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

    return PaddleOCR(lang="japan", use_angle_cls=True, show_log=False)


def _flatten_lines(result: list[Any]) -> str:
    """
    PaddleOCR returns nested structure: [ [ [box, (text, conf)], ... ] ].
    We extract texts in returned order.
    """
    if not result:
        return ""
    lines: list[str] = []
    for page in result:
        if not page:
            continue
        for entry in page:
            try:
                text = entry[1][0]
            except (IndexError, TypeError):
                continue
            if text:
                lines.append(text)
    return "\n".join(lines)


def _extract_boxes(result: list[Any]) -> list[list[list[float]]]:
    """Extract bounding boxes from PaddleOCR result."""
    boxes: list[list[list[float]]] = []
    if not result:
        return boxes
    for page in result:
        if not page:
            continue
        for entry in page:
            try:
                box = entry[0]
                boxes.append(box)
            except (IndexError, TypeError):
                continue
    return boxes


def _crop_box(img: Image.Image, box: list[list[float]], padding: int = 3) -> Image.Image:
    """Crop a region from image given a 4-point bounding box."""
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]
    x0 = max(0, int(min(xs)) - padding)
    y0 = max(0, int(min(ys)) - padding)
    x1 = min(img.width, int(max(xs)) + padding)
    y1 = min(img.height, int(max(ys)) + padding)
    return img.crop((x0, y0, x1, y1))


def _sort_boxes_vertical(boxes: list[list[list[float]]]) -> list[list[list[float]]]:
    """Sort boxes for vertical Japanese text: right-to-left columns, top-to-bottom within column."""
    if not boxes:
        return boxes

    def center(box: list[list[float]]) -> tuple[float, float]:
        cx = sum(p[0] for p in box) / len(box)
        cy = sum(p[1] for p in box) / len(box)
        return cx, cy

    centers = [(center(b), b) for b in boxes]
    # Sort primarily by X descending (right-to-left), then Y ascending (top-to-bottom)
    centers.sort(key=lambda item: (-item[0][0], item[0][1]))
    return [b for _, b in centers]


def _sort_boxes_horizontal(boxes: list[list[list[float]]]) -> list[list[list[float]]]:
    """Sort boxes for horizontal text: top-to-bottom, left-to-right."""
    if not boxes:
        return boxes

    def center(box: list[list[float]]) -> tuple[float, float]:
        cx = sum(p[0] for p in box) / len(box)
        cy = sum(p[1] for p in box) / len(box)
        return cx, cy

    centers = [(center(b), b) for b in boxes]
    centers.sort(key=lambda item: (item[0][1], item[0][0]))
    return [b for _, b in centers]


# ---------------------------------------------------------------------------
# Engine: manga-ocr (PaddleOCR detection + manga-ocr recognition)
# ---------------------------------------------------------------------------

def _ocr_manga(image_path: Path, vertical: bool) -> str:
    """
    Use PaddleOCR for text detection (bounding boxes) and manga-ocr for recognition.
    manga-ocr handles vertical/horizontal Japanese text natively per crop.
    """
    mocr = _get_manga_ocr()
    paddle = _get_paddle_ocr()
    img = Image.open(image_path).convert("RGB")
    arr = np.array(img)

    # Detection only — we only need bounding boxes
    result = paddle.ocr(arr, cls=True)
    boxes = _extract_boxes(result)

    if not boxes:
        return ""

    # Sort boxes by reading order
    boxes = _sort_boxes_vertical(boxes) if vertical else _sort_boxes_horizontal(boxes)

    lines: list[str] = []
    for box in boxes:
        crop = _crop_box(img, box)
        text = mocr(crop)
        if text and text.strip():
            lines.append(text.strip())

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Engine: PaddleOCR (detection + recognition)
# ---------------------------------------------------------------------------

def _ocr_paddle(image_path: Path, vertical: bool) -> str:
    """Run PaddleOCR on a single image. Rotates 90deg CCW for vertical text."""
    ocr = _get_paddle_ocr()
    img = Image.open(image_path).convert("RGB")
    if vertical:
        img = img.rotate(90, expand=True)

    arr = np.array(img)
    result = ocr.ocr(arr, cls=True)
    return _flatten_lines(result)


# ---------------------------------------------------------------------------
# Engine: GPT-4.1-mini Vision
# ---------------------------------------------------------------------------

_GPT4V_SYSTEM_PROMPT = """\
あなたは日本語書籍のOCRエンジンです。画像内の全テキストを読み取り、そのまま出力してください。
解像度やスタイルに関する注釈・コメント・質問は一切不要です。読めるテキストだけを出力してください。
- 縦書きの場合: 右列→左列の順、各列は上→下
- ルビ（ふりがな）は除外し本文のみ
- ページ番号・ヘッダー・フッターは除外
- Markdownは使わずプレーンテキスト
- テキストがない画像の場合のみ空文字を返す"""


@lru_cache(maxsize=1)
def _get_openai_client() -> Any:
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise OCRUnavailableError(
            "openai is not installed. Install with: pip install openai"
        ) from exc

    # Load .env if present
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))

    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        raise OCRUnavailableError(
            "OPENAI_API_KEY not set. Add it to .env or environment variables."
        )
    return OpenAI(api_key=api_key)


def _ocr_gpt4v(image_path: Path, vertical: bool) -> str:
    """Run OCR via GPT-4.1-mini vision API."""
    client = _get_openai_client()

    # Encode image as base64
    image_data = image_path.read_bytes()
    b64 = base64.b64encode(image_data).decode("ascii")
    mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

    model = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _GPT4V_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"},
                    },
                ],
            },
        ],
        max_completion_tokens=4096,
    )
    return response.choices[0].message.content or ""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def ocr_image(image_path: Path, vertical: bool, engine: OcrEngine = OcrEngine.MANGA) -> str:
    """Run OCR on a single image using the specified engine."""
    if engine == OcrEngine.MANGA:
        return _ocr_manga(image_path, vertical=vertical)
    if engine == OcrEngine.GPT4V:
        return _ocr_gpt4v(image_path, vertical=vertical)
    return _ocr_paddle(image_path, vertical=vertical)

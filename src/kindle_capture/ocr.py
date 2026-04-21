from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image


class OCRUnavailableError(RuntimeError):
    """Raised when paddleocr is not installed in the current environment."""


@lru_cache(maxsize=1)
def _get_ocr() -> Any:
    try:
        from paddleocr import PaddleOCR
    except ImportError as exc:
        raise OCRUnavailableError(
            "paddleocr is not installed. Install with: pip install -e \".[ocr]\""
        ) from exc

    return PaddleOCR(lang="japan", use_angle_cls=True, show_log=False)


def _flatten_lines(result: list[Any]) -> str:
    """
    PaddleOCR returns nested structure: [ [ [box, (text, conf)], ... ] ].
    We extract texts in returned order (which is roughly top-to-bottom for horizontal output).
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


def ocr_image(image_path: Path, vertical: bool) -> str:
    """
    Run OCR on a single image. For vertical Japanese text, rotate 90deg clockwise so columns
    become rows; PaddleOCR then reads them in natural order.
    """
    ocr = _get_ocr()
    img = Image.open(image_path).convert("RGB")
    if vertical:
        img = img.rotate(-90, expand=True)
    import numpy as np  # noqa: WPS433  -- numpy is a transitive dep of paddle

    arr = np.array(img)
    result = ocr.ocr(arr, cls=True)
    return _flatten_lines(result)

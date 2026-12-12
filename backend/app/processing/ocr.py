"""OCR with RapidOCR (PaddleOCR models on ONNX Runtime) plus clean-up for poor-quality scans."""
from __future__ import annotations

import logging
import threading

import cv2
import numpy as np

from .layout import build_lines

log = logging.getLogger(__name__)
_local = threading.local()


def _engine():
    eng = getattr(_local, "engine", None)
    if eng is None:
        from rapidocr import RapidOCR

        eng = RapidOCR(params={"Global.log_level": "error"}) if _accepts_params() else RapidOCR()
        _local.engine = eng
    return eng


def _accepts_params() -> bool:
    try:
        from rapidocr import RapidOCR  # noqa: F401
        import inspect

        return "params" in inspect.signature(RapidOCR.__init__).parameters
    except Exception:  # pragma: no cover
        return False


def _run(img: np.ndarray) -> tuple[str, float, int]:
    res = _engine()(img)
    boxes, txts, scores = getattr(res, "boxes", None), getattr(res, "txts", None), getattr(res, "scores", None)
    if boxes is None or txts is None or len(txts) == 0:
        return "", 0.0, 0
    words = []
    for box, txt in zip(boxes, txts):
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        words.append((float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys)), str(txt)))
    conf = float(np.mean(scores)) if scores is not None and len(scores) else 0.0
    return build_lines(words), conf, len(txts)


def enhance(img: np.ndarray) -> np.ndarray:
    """Grayscale, upscale small images, denoise, boost contrast, deskew."""
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img
    h, w = gray.shape[:2]
    if w < 1600:
        scale = 1600 / max(w, 1)
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    gray = cv2.medianBlur(gray, 3)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    gray = deskew(gray)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)


def deskew(gray: np.ndarray) -> np.ndarray:
    try:
        thr = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
        coords = np.column_stack(np.where(thr > 0))
        if len(coords) < 50:
            return gray
        angle = cv2.minAreaRect(coords.astype(np.float32))[-1]
        if angle > 45:
            angle -= 90
        if abs(angle) < 0.5 or abs(angle) > 15:
            return gray
        h, w = gray.shape[:2]
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    except cv2.error:
        return gray


def ocr_image(img: np.ndarray, retry_below: float = 0.85) -> tuple[str, float]:
    """OCR an RGB image. When the first pass is weak, retry on an enhanced copy and keep the better pass."""
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    elif img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_RGBA2RGB)
    text, conf, n = _run(img)
    if conf < retry_below or n < 3:
        t2, c2, n2 = _run(enhance(img))
        if c2 * max(n2, 1) > conf * max(n, 1):
            log.debug("enhanced OCR pass kept (%.2f -> %.2f)", conf, c2)
            text, conf = t2, c2
    return text, round(conf, 4)

"""Image OCR for JPG / PNG / TIFF (including multi-page TIFF)."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError

from .ocr import ocr_image
from .types import ExtractedContent, PageText, ProcessingError

Image.MAX_IMAGE_PIXELS = 120_000_000  # decompression-bomb guard (~11k x 11k)


def process_image(path: Path, *, retry_below: float = 0.85,
                  on_progress: Callable[[int, int], None] | None = None) -> ExtractedContent:
    try:
        with Image.open(path) as probe:
            probe.verify()  # catches truncated / corrupted files early
        img = Image.open(path)
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ProcessingError(f"Corrupted or unreadable image: {exc}") from exc

    with img:
        frames = getattr(img, "n_frames", 1)
        out = ExtractedContent(page_count=frames)
        for idx, frame in enumerate(ImageSequence.Iterator(img), start=1):
            try:
                rgb = ImageOps.exif_transpose(frame.convert("RGB"))
                text, conf = ocr_image(np.asarray(rgb), retry_below)
                out.pages.append(PageText(idx, f"image {idx}" if frames > 1 else "image", "ocr", text, conf))
                if conf and conf < 0.6:
                    out.warnings.append(f"Image {idx}: low OCR confidence ({conf:.2f})")
                if not text.strip():
                    out.warnings.append(f"Image {idx}: no text detected")
            except Exception as exc:
                out.pages.append(PageText(idx, f"image {idx}", "failed", ""))
                out.warnings.append(f"Image {idx} could not be read: {exc}")
            if on_progress:
                on_progress(idx, frames)
        if all(p.method == "failed" for p in out.pages):
            raise ProcessingError("Image could not be read")
        return out

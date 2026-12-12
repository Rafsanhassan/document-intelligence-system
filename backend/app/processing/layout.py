"""Rebuild reading-order text lines from positioned words (PDF words or OCR boxes).

Columns are kept apart with two or more spaces, which the extractor relies on to split
"label   value" pairs and table cells.
"""
from __future__ import annotations

from statistics import median

Word = tuple[float, float, float, float, str]  # x0, y0, x1, y1, text


def build_lines(words: list[Word]) -> str:
    words = [w for w in words if w[4] and w[4].strip()]
    if not words:
        return ""
    heights = [max(w[3] - w[1], 1.0) for w in words]
    h = median(heights)
    words.sort(key=lambda w: ((w[1] + w[3]) / 2, w[0]))

    rows: list[list[Word]] = []
    centers: list[float] = []
    for w in words:
        c = (w[1] + w[3]) / 2
        if rows and abs(c - centers[-1]) <= h * 0.5:
            rows[-1].append(w)
            centers[-1] = (centers[-1] * (len(rows[-1]) - 1) + c) / len(rows[-1])
        else:
            rows.append([w])
            centers.append(c)

    out = []
    for row in rows:
        row.sort(key=lambda w: w[0])
        char_w = median([(w[2] - w[0]) / max(len(w[4]), 1) for w in row]) or 1.0
        parts = [row[0][4]]
        for prev, cur in zip(row, row[1:]):
            gap = cur[0] - prev[2]
            parts.append("   " if gap > char_w * 2.5 else " ")
            parts.append(cur[4])
        out.append("".join(parts).strip())
    return "\n".join(out)

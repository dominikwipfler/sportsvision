"""
OCR-based extraction of game time and score from the video scoreboard.

Crops a configurable ROI from the frame, preprocesses it for Tesseract,
and parses game time (MM:SS) and home/away scores with regex.

Requires pytesseract (Python wrapper) and the Tesseract system binary.
Install both before use:
    uv sync --all-extras          # installs pytesseract Python package
    # system: apt install tesseract-ocr  /  brew install tesseract  /  winget install UB-Mannheim.TesseractOCR
"""

from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# ROI configuration — placeholder coordinates.
# Run scripts/calibrate_roi.py on a real video frame, then update these values.
# ---------------------------------------------------------------------------
ROI_X: int = 0
ROI_Y: int = 963
ROI_WIDTH: int = 520
ROI_HEIGHT: int = 90

_TESSERACT_CONFIG = "--psm 7 -c tessedit_char_whitelist=0123456789:"

# Standard Tesseract install location on Windows (not on PATH by default).
_WINDOWS_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

try:
    import pytesseract

    # On Linux/macOS (and in Docker) the `tesseract` binary is found on PATH, so
    # we leave pytesseract's default alone. Only point it at an explicit binary
    # when one is configured via TESSERACT_CMD, or on Windows where the default
    # install isn't on PATH.
    if _cmd := os.environ.get("TESSERACT_CMD"):
        pytesseract.pytesseract.tesseract_cmd = _cmd
    elif sys.platform == "win32" and Path(_WINDOWS_TESSERACT).exists():
        pytesseract.pytesseract.tesseract_cmd = _WINDOWS_TESSERACT
    AVAILABLE: bool = True
except ImportError:
    AVAILABLE = False


@dataclass(frozen=True)
class ScoreboardReading:
    frame_number: int
    timestamp_sec: float
    game_time: str | None  # "MM:SS" or None when OCR yields no match
    score_home: int | None
    score_away: int | None


def _preprocess(frame: np.ndarray) -> np.ndarray:  # type: ignore[type-arg]
    """Crop the scoreboard ROI and prepare it for Tesseract."""
    roi = frame[ROI_Y : ROI_Y + ROI_HEIGHT, ROI_X : ROI_X + ROI_WIDTH]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    enhanced = cv2.convertScaleAbs(gray, alpha=1.5, beta=0)
    _, binary = cv2.threshold(enhanced, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    upscaled: np.ndarray = cv2.resize(  # type: ignore[type-arg]
        binary, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC
    )
    return upscaled


def _parse_reading(text: str) -> tuple[str | None, int | None, int | None]:
    """Return (game_time, score_home, score_away) parsed from raw Tesseract output."""
    time_match = re.search(r"\b(\d{1,2}):([0-5]\d)\b", text)
    game_time = f"{time_match.group(1)}:{time_match.group(2)}" if time_match else None

    # Strip timestamps so their digits don't leak into the score candidates.
    cleaned = re.sub(r"\d{1,2}:\d{2}", " ", text)

    # Collect standalone 1-2 digit integers (handball scores stay ≤ 99).
    candidates = [int(m) for m in re.findall(r"\b(\d{1,2})\b", cleaned) if int(m) <= 99]

    score_home = candidates[0] if len(candidates) >= 1 else None
    score_away = candidates[1] if len(candidates) >= 2 else None

    return game_time, score_home, score_away


def extract_scoreboard(
    frame: np.ndarray,  # type: ignore[type-arg]
    frame_number: int,
    timestamp_sec: float,
) -> ScoreboardReading:
    """
    Extract game time and score from one video frame.

    Preprocesses the ROI region and runs Tesseract OCR.
    Returns a ScoreboardReading with NULL fields when OCR fails or yields
    no parseable values.
    """
    preprocessed = _preprocess(frame)
    try:
        text: str = pytesseract.image_to_string(  # type: ignore[name-defined]
            preprocessed, config=_TESSERACT_CONFIG
        )
    except Exception as exc:
        logger.warning("Tesseract OCR failed on frame %d: %s", frame_number, exc)
        return ScoreboardReading(
            frame_number=frame_number,
            timestamp_sec=timestamp_sec,
            game_time=None,
            score_home=None,
            score_away=None,
        )

    game_time, score_home, score_away = _parse_reading(text)
    logger.debug(
        "frame %d: game_time=%s home=%s away=%s (raw=%r)",
        frame_number,
        game_time,
        score_home,
        score_away,
        text.strip(),
    )
    return ScoreboardReading(
        frame_number=frame_number,
        timestamp_sec=timestamp_sec,
        game_time=game_time,
        score_home=score_home,
        score_away=score_away,
    )

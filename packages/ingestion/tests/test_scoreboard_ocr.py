"""Unit tests for scoreboard OCR parsing — no real frames, no Tesseract required."""

from ingestion.scoreboard_ocr import _parse_reading


def test_full_reading() -> None:
    game_time, home, away = _parse_reading("25:30 18 14")
    assert game_time == "25:30"
    assert home == 18
    assert away == 14


def test_minutes_only_no_seconds() -> None:
    # OCR missed the colon and seconds — no game time, but scores still parseable.
    game_time, home, away = _parse_reading("25 18 14")
    assert game_time is None
    assert home == 25
    assert away == 18


def test_equal_score() -> None:
    game_time, home, away = _parse_reading("30:00 15 15")
    assert game_time == "30:00"
    assert home == 15
    assert away == 15


def test_empty_string() -> None:
    game_time, home, away = _parse_reading("")
    assert game_time is None
    assert home is None
    assert away is None

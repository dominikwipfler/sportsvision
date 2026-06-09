"""Unit tests for goal detection — uses in-memory DuckDB, no video required."""

from __future__ import annotations

import duckdb

from ingestion.goal_detector import detect_goals, save_goals


def _setup_db(readings: list[tuple]) -> duckdb.DuckDBPyConnection:
    """Return an in-memory DB with scoreboard_readings populated from *readings*.

    Each tuple: (match_id, frame_number, timestamp_sec, game_time, score_home, score_away)
    """
    con = duckdb.connect(":memory:")
    con.execute(
        """
        CREATE TABLE scoreboard_readings (
            match_id      VARCHAR NOT NULL,
            frame_number  INTEGER NOT NULL,
            timestamp_sec DOUBLE  NOT NULL,
            game_time     VARCHAR,
            score_home    INTEGER,
            score_away    INTEGER,
            PRIMARY KEY (match_id, frame_number)
        )
        """
    )
    for row in readings:
        con.execute("INSERT INTO scoreboard_readings VALUES (?, ?, ?, ?, ?, ?)", list(row))
    return con


def test_home_goal() -> None:
    con = _setup_db(
        [
            ("m1", 0, 0.0, "10:00", 5, 3),
            ("m1", 30, 1.0, "10:01", 6, 3),
        ]
    )
    goals = detect_goals(con, "m1")
    assert len(goals) == 1
    assert goals[0].team == "home"
    assert goals[0].score_home == 6
    assert goals[0].score_away == 3
    assert goals[0].frame_number == 30


def test_away_goal() -> None:
    con = _setup_db(
        [
            ("m1", 0, 0.0, "10:00", 5, 3),
            ("m1", 30, 1.0, "10:01", 5, 4),
        ]
    )
    goals = detect_goals(con, "m1")
    assert len(goals) == 1
    assert goals[0].team == "away"
    assert goals[0].score_home == 5
    assert goals[0].score_away == 4


def test_two_goals_different_teams() -> None:
    con = _setup_db(
        [
            ("m1", 0, 0.0, "10:00", 5, 3),
            ("m1", 30, 1.0, "10:01", 6, 3),
            ("m1", 60, 2.0, "10:02", 6, 4),
        ]
    )
    goals = detect_goals(con, "m1")
    assert len(goals) == 2
    assert goals[0].team == "home"
    assert goals[1].team == "away"


def test_ocr_outlier_ignored_then_correct_goal() -> None:
    con = _setup_db(
        [
            ("m1", 0, 0.0, "10:00", 5, 3),
            ("m1", 30, 1.0, "10:01", 11, 3),  # +6 jump — OCR error, prev stays (5, 3)
            ("m1", 60, 2.0, "10:02", 6, 3),  # +1 relative to prev (5, 3) — valid goal
        ]
    )
    goals = detect_goals(con, "m1")
    assert len(goals) == 1
    assert goals[0].team == "home"
    assert goals[0].frame_number == 60


def test_no_goals_stable_score() -> None:
    con = _setup_db(
        [
            ("m1", 0, 0.0, "10:00", 5, 3),
            ("m1", 30, 1.0, "10:01", 5, 3),
            ("m1", 60, 2.0, "10:02", 5, 3),
        ]
    )
    assert detect_goals(con, "m1") == []


def test_single_reading_no_goals() -> None:
    con = _setup_db(
        [
            ("m1", 0, 0.0, "10:00", 5, 3),
        ]
    )
    assert detect_goals(con, "m1") == []


def test_match_id_without_entries() -> None:
    con = _setup_db(
        [
            ("m1", 0, 0.0, "10:00", 5, 3),
        ]
    )
    assert detect_goals(con, "no_such_match") == []


def test_save_goals_creates_table_and_persists() -> None:
    con = _setup_db(
        [
            ("m1", 0, 0.0, "10:00", 5, 3),
            ("m1", 30, 1.0, "10:01", 6, 3),
        ]
    )
    goals = detect_goals(con, "m1")
    save_goals(con, goals)
    rows = con.execute(
        "SELECT team, score_home, score_away FROM goal_events WHERE match_id = 'm1'"
    ).fetchall()
    assert len(rows) == 1
    assert rows[0] == ("home", 6, 3)

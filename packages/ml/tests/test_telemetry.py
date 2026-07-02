"""Unit tests for run telemetry (twin of ingestion/telemetry.py) — no GPU needed."""

import json

import duckdb
import pytest

from ml.telemetry import TelemetryRecorder

pytestmark = pytest.mark.unit


@pytest.fixture
def conn() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(":memory:")


def test_steps_written_to_duckdb(conn: duckdb.DuckDBPyConnection) -> None:
    rec = TelemetryRecorder("ml", "m1", device="cpu")
    with rec.step("step1_action_predictions") as handle:
        handle.add(skipped="no checkpoint")
    with rec.step("step2_formations"):
        pass
    rec.finish(conn)

    run = conn.execute("SELECT match_id, package, status, device FROM telemetry_runs").fetchone()
    assert run == ("m1", "ml", "completed", "cpu")

    steps = conn.execute("SELECT step, extra_json FROM run_steps ORDER BY step_id").fetchall()
    assert [s[0] for s in steps] == ["step1_action_predictions", "step2_formations"]
    assert json.loads(steps[0][1]) == {"skipped": "no checkpoint"}


def test_failed_run_records_status(conn: duckdb.DuckDBPyConnection) -> None:
    rec = TelemetryRecorder("ml", "m1")
    with pytest.raises(RuntimeError), rec.step("exploding"):
        raise RuntimeError("boom")
    rec.finish(conn, status="failed")

    assert conn.execute("SELECT status FROM telemetry_runs").fetchone() == ("failed",)
    assert conn.execute("SELECT count(*) FROM run_steps").fetchone() == (1,)


def test_disabled_recorder_is_a_noop(conn: duckdb.DuckDBPyConnection) -> None:
    rec = TelemetryRecorder("ml", "m1", enabled=False)
    rec.start_sampling()
    with rec.step("anything"):
        pass
    rec.finish(conn)
    rec.log_summary()

    tables = {row[0] for row in conn.execute("SHOW TABLES").fetchall()}
    assert "telemetry_runs" not in tables


def test_finish_is_idempotent(conn: duckdb.DuckDBPyConnection) -> None:
    rec = TelemetryRecorder("ml", "m1")
    rec.finish(conn)
    rec.finish(conn)
    assert conn.execute("SELECT count(*) FROM telemetry_runs").fetchone() == (1,)

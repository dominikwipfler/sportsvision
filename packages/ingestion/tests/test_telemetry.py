"""Unit tests for run telemetry — uses an in-memory DuckDB connection, no GPU."""

import json
import time

import duckdb
import pytest

from ingestion.telemetry import TelemetryRecorder, _gpu_index, _GpuProbe

pytestmark = pytest.mark.unit


@pytest.fixture
def conn() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(":memory:")


def test_steps_recorded_in_order_with_durations(conn: duckdb.DuckDBPyConnection) -> None:
    rec = TelemetryRecorder("ingestion", "m1")
    with rec.step("first"):
        time.sleep(0.01)
    with rec.step("second") as handle:
        handle.add(frames=42)
    rec.finish(conn)

    run = conn.execute("SELECT match_id, package, status FROM telemetry_runs").fetchone()
    assert run == ("m1", "ingestion", "completed")

    steps = conn.execute(
        "SELECT step_id, step, duration_s, extra_json FROM run_steps ORDER BY step_id"
    ).fetchall()
    assert [(s[0], s[1]) for s in steps] == [(0, "first"), (1, "second")]
    assert steps[0][2] >= 0.01
    assert json.loads(steps[1][3]) == {"frames": 42}
    # elapsed offsets are monotonic across steps
    bounds = conn.execute(
        "SELECT start_elapsed_s, end_elapsed_s FROM run_steps ORDER BY step_id"
    ).fetchall()
    assert bounds[0][0] <= bounds[0][1] <= bounds[1][0] <= bounds[1][1]


def test_step_row_written_when_body_raises(conn: duckdb.DuckDBPyConnection) -> None:
    rec = TelemetryRecorder("ingestion", "m1")
    with pytest.raises(ValueError, match="boom"), rec.step("exploding"):
        raise ValueError("boom")
    rec.finish(conn, status="failed")

    assert conn.execute("SELECT step FROM run_steps").fetchone() == ("exploding",)
    assert conn.execute("SELECT status FROM telemetry_runs").fetchone() == ("failed",)


def test_frame_accumulator_windows(conn: duckdb.DuckDBPyConnection) -> None:
    rec = TelemetryRecorder("ingestion", "m1")
    acc = rec.frame_accumulator(window_size=100)
    for frame_id in range(250):
        with acc.measure("detect"):
            pass
        if frame_id % 10 == 0:  # sparse substep, like scoreboard OCR
            with acc.measure("ocr"):
                pass
        acc.tick(frame_id)
    acc.close()
    rec.finish(conn)

    windows = conn.execute(
        """
        SELECT window_start, window_end, frames, calls, mean_ms, max_ms
        FROM frame_timings WHERE substep = 'detect' ORDER BY window_start
        """
    ).fetchall()
    assert [(w[0], w[1], w[2]) for w in windows] == [(0, 99, 100), (100, 199, 100), (200, 249, 50)]
    assert all(w[3] == w[2] for w in windows)  # one detect call per frame
    assert all(w[5] >= w[4] >= 0 for w in windows)  # max_ms >= mean_ms

    ocr_calls = conn.execute(
        "SELECT sum(calls) FROM frame_timings WHERE substep = 'ocr'"
    ).fetchone()
    assert ocr_calls == (25,)


def test_sampler_collects_cpu_and_degrades_without_gpu(
    conn: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate a machine without nvidia-ml-py
    import builtins

    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "pynvml":
            raise ImportError("No module named 'pynvml'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    rec = TelemetryRecorder("ingestion", "m1", sample_interval_s=0.01)
    rec.start_sampling()
    time.sleep(0.15)
    rec.finish(conn)

    samples = conn.execute(
        "SELECT cpu_percent, rss_mb, gpu_util_percent, gpu_mem_mb FROM resource_samples"
    ).fetchall()
    assert len(samples) >= 1
    assert all(s[0] is not None and s[1] is not None for s in samples)
    assert all(s[2] is None and s[3] is None for s in samples)


def test_disabled_recorder_is_a_noop(conn: duckdb.DuckDBPyConnection) -> None:
    rec = TelemetryRecorder("ingestion", "m1", enabled=False)
    assert rec.run_id == ""
    rec.start_sampling()
    with rec.step("anything") as handle:
        handle.add(x=1)
    acc = rec.frame_accumulator(10)
    with acc.measure("detect"):
        pass
    acc.tick(0)
    acc.close()
    rec.finish(conn)
    rec.log_summary()

    tables = {row[0] for row in conn.execute("SHOW TABLES").fetchall()}
    assert "telemetry_runs" not in tables


def test_finish_is_idempotent(conn: duckdb.DuckDBPyConnection) -> None:
    rec = TelemetryRecorder("ingestion", "m1")
    with rec.step("only"):
        pass
    rec.finish(conn)
    rec.finish(conn)

    assert conn.execute("SELECT count(*) FROM telemetry_runs").fetchone() == (1,)
    assert conn.execute("SELECT count(*) FROM run_steps").fetchone() == (1,)


def test_gpu_probe_degrades_gracefully() -> None:
    # index 9999 never exists — even with a driver present this must not raise
    probe = _GpuProbe(9999)
    assert probe.read() == (None, None, None)
    probe.shutdown()


def test_gpu_index_parsing() -> None:
    assert _gpu_index("cuda:1") == 1
    assert _gpu_index("cuda") == 0
    assert _gpu_index("auto") == 0
    assert _gpu_index("cpu") == 0
    assert _gpu_index(None) == 0

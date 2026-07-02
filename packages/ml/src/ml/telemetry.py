"""
Run telemetry: per-step timings, per-frame substep windows and CPU/GPU
resource samples, persisted to DuckDB for post-hoc bottleneck analysis
(see notebooks/pipeline_telemetry_eda.ipynb).

Twin module: packages/ingestion/src/ingestion/telemetry.py — packages must not import each
other, so the file is duplicated. Keep the two copies in sync.

Threading model: the sampler thread only appends to an in-memory buffer under
a lock — all DuckDB writes happen on the main thread in `finish()` (DuckDB
connections are not thread-safe).
"""

from __future__ import annotations

import contextlib
import json
import logging
import socket
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import duckdb
import psutil

logger = logging.getLogger(__name__)

_TELEMETRY_DDL = """
CREATE TABLE IF NOT EXISTS telemetry_runs (
    run_id        TEXT PRIMARY KEY,
    match_id      TEXT NOT NULL,
    package       TEXT NOT NULL,
    started_at    TIMESTAMP NOT NULL,
    finished_at   TIMESTAMP,
    status        TEXT NOT NULL,
    hostname      TEXT,
    device        TEXT,
    settings_json TEXT
);

CREATE TABLE IF NOT EXISTS run_steps (
    run_id          TEXT NOT NULL,
    step_id         INTEGER NOT NULL,
    step            TEXT NOT NULL,
    started_at      TIMESTAMP NOT NULL,
    finished_at     TIMESTAMP NOT NULL,
    start_elapsed_s DOUBLE NOT NULL,
    end_elapsed_s   DOUBLE NOT NULL,
    duration_s      DOUBLE NOT NULL,
    extra_json      TEXT,
    PRIMARY KEY (run_id, step_id)
);

CREATE TABLE IF NOT EXISTS resource_samples (
    run_id              TEXT NOT NULL,
    sampled_at          TIMESTAMP NOT NULL,
    elapsed_s           DOUBLE NOT NULL,
    cpu_percent         DOUBLE,
    process_cpu_percent DOUBLE,
    rss_mb              DOUBLE,
    ram_percent         DOUBLE,
    gpu_util_percent    DOUBLE,
    gpu_mem_mb          DOUBLE,
    gpu_power_w         DOUBLE,
    PRIMARY KEY (run_id, elapsed_s)
);

CREATE TABLE IF NOT EXISTS frame_timings (
    run_id          TEXT NOT NULL,
    window_start    INTEGER NOT NULL,
    window_end      INTEGER NOT NULL,
    frames          INTEGER NOT NULL,
    substep         TEXT NOT NULL,
    calls           INTEGER NOT NULL,
    total_s         DOUBLE NOT NULL,
    mean_ms         DOUBLE NOT NULL,
    max_ms          DOUBLE NOT NULL,
    start_elapsed_s DOUBLE NOT NULL,
    end_elapsed_s   DOUBLE NOT NULL,
    PRIMARY KEY (run_id, window_start, substep)
);
"""


class StepHandle:
    """Yielded by TelemetryRecorder.step(); collects extra metadata for the row."""

    def __init__(self) -> None:
        self.extra: dict[str, Any] = {}

    def add(self, **extra: Any) -> None:
        self.extra.update(extra)


class _GpuProbe:
    """
    Wraps pynvml (nvidia-ml-py) behind a graceful-degradation boundary:
    missing package, missing driver or missing GPU all resolve to NULL columns.
    """

    def __init__(self, index: int) -> None:
        self._pynvml: Any | None = None
        self._handle: Any | None = None
        try:
            import pynvml

            pynvml.nvmlInit()
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(index)
            self._pynvml = pynvml
        except Exception as exc:  # NVML raises driver-specific errors
            logger.info("GPU sampling unavailable (%s) — gpu_* columns will be NULL", exc)

    def read(self) -> tuple[float | None, float | None, float | None]:
        """Return (util_percent, mem_mb, power_w), NULLs when unavailable."""
        if self._pynvml is None:
            return None, None, None
        try:
            util = float(self._pynvml.nvmlDeviceGetUtilizationRates(self._handle).gpu)
            mem_mb = float(self._pynvml.nvmlDeviceGetMemoryInfo(self._handle).used) / 2**20
            power_w = float(self._pynvml.nvmlDeviceGetPowerUsage(self._handle)) / 1000.0
            return util, mem_mb, power_w
        except Exception:
            return None, None, None

    def shutdown(self) -> None:
        if self._pynvml is not None:
            with contextlib.suppress(Exception):
                self._pynvml.nvmlShutdown()


def _gpu_index(device: str | None) -> int:
    """'cuda:1' → 1; everything else ('auto', 'cuda', 'cpu', None) → 0."""
    if device and ":" in device:
        with contextlib.suppress(ValueError):
            return int(device.split(":", 1)[1])
    return 0


class SubstepAccumulator:
    """
    Aggregates per-frame substep durations into fixed-size frame windows
    (sum / mean / max per substep) instead of one row per frame — a full match
    would otherwise produce ~1M rows for no extra analytical value.

    Usage: wrap each substep in `measure(name)`, call `tick(frame_id)` once
    per processed frame, `close()` after the loop.
    """

    def __init__(self, recorder: TelemetryRecorder | None, window_size: int) -> None:
        if recorder is not None and not recorder.enabled:
            recorder = None
        self._recorder = recorder
        self._window_size = window_size
        self._enabled = recorder is not None
        self._sums: dict[str, float] = {}
        self._maxes: dict[str, float] = {}
        self._calls: dict[str, int] = {}
        self._frames = 0
        self._first_frame = 0
        self._last_frame = 0
        self._window_start_elapsed = recorder.elapsed_s() if recorder is not None else 0.0

    @contextlib.contextmanager
    def measure(self, substep: str) -> Iterator[None]:
        if not self._enabled:
            yield
            return
        start = time.perf_counter()
        try:
            yield
        finally:
            duration = time.perf_counter() - start
            self._sums[substep] = self._sums.get(substep, 0.0) + duration
            self._calls[substep] = self._calls.get(substep, 0) + 1
            if duration > self._maxes.get(substep, 0.0):
                self._maxes[substep] = duration

    def tick(self, frame_id: int) -> None:
        if not self._enabled:
            return
        if self._frames == 0:
            self._first_frame = frame_id
        self._last_frame = frame_id
        self._frames += 1
        if self._frames >= self._window_size:
            self._flush_window()

    def close(self) -> None:
        if self._enabled and self._frames > 0:
            self._flush_window()

    def _flush_window(self) -> None:
        assert self._recorder is not None
        end_elapsed = self._recorder.elapsed_s()
        for substep, total in self._sums.items():
            calls = self._calls[substep]
            self._recorder.add_frame_window(
                window_start=self._first_frame,
                window_end=self._last_frame,
                frames=self._frames,
                substep=substep,
                calls=calls,
                total_s=total,
                mean_ms=total / calls * 1000.0,
                max_ms=self._maxes[substep] * 1000.0,
                start_elapsed_s=self._window_start_elapsed,
                end_elapsed_s=end_elapsed,
            )
        self._sums.clear()
        self._maxes.clear()
        self._calls.clear()
        self._frames = 0
        self._window_start_elapsed = end_elapsed


class TelemetryRecorder:
    """
    Records step timings and periodic resource samples for one pipeline run.

    Everything is buffered in memory; `finish(conn, status)` applies the DDL
    and writes all rows in one commit from the calling (main) thread.
    When `enabled=False` every method is a no-op.
    """

    def __init__(
        self,
        package: str,
        match_id: str,
        *,
        enabled: bool = True,
        sample_interval_s: float = 1.0,
        device: str | None = None,
        settings_json: str | None = None,
    ) -> None:
        self.enabled = enabled
        self.run_id = uuid.uuid4().hex[:12] if enabled else ""
        self._package = package
        self._match_id = match_id
        self._sample_interval_s = sample_interval_s
        self._device = device
        self._settings_json = settings_json
        self._started_at = datetime.now()  # local time, matches log output
        self._origin = time.perf_counter()
        self._steps: list[dict[str, Any]] = []
        self._frame_windows: list[dict[str, Any]] = []
        self._samples: list[dict[str, Any]] = []
        self._samples_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._sampler: threading.Thread | None = None
        self._finished = False

    def elapsed_s(self) -> float:
        return time.perf_counter() - self._origin

    # -- step timing --------------------------------------------------------

    @contextlib.contextmanager
    def step(self, name: str) -> Iterator[StepHandle]:
        handle = StepHandle()
        if not self.enabled:
            yield handle
            return
        started_at = datetime.now()
        start_elapsed = self.elapsed_s()
        try:
            yield handle
        finally:
            end_elapsed = self.elapsed_s()
            self._steps.append(
                {
                    "step_id": len(self._steps),
                    "step": name,
                    "started_at": started_at,
                    "finished_at": datetime.now(),
                    "start_elapsed_s": start_elapsed,
                    "end_elapsed_s": end_elapsed,
                    "duration_s": end_elapsed - start_elapsed,
                    "extra_json": json.dumps(handle.extra) if handle.extra else None,
                }
            )

    def frame_accumulator(self, window_size: int = 100) -> SubstepAccumulator:
        return SubstepAccumulator(self if self.enabled else None, window_size)

    def add_frame_window(self, **row: Any) -> None:
        self._frame_windows.append(row)

    # -- resource sampling ---------------------------------------------------

    def start_sampling(self) -> None:
        if not self.enabled or self._sampler is not None:
            return
        self._sampler = threading.Thread(
            target=self._sample_loop, name="telemetry-sampler", daemon=True
        )
        self._sampler.start()

    def stop_sampling(self) -> None:
        if self._sampler is None:
            return
        self._stop_event.set()
        self._sampler.join(timeout=self._sample_interval_s + 5.0)
        self._sampler = None

    def _sample_loop(self) -> None:
        process = psutil.Process()
        # First cpu_percent(None) call always returns 0.0 — prime both counters.
        psutil.cpu_percent(None)
        process.cpu_percent(None)
        gpu = _GpuProbe(_gpu_index(self._device))
        try:
            while not self._stop_event.wait(self._sample_interval_s):
                gpu_util, gpu_mem_mb, gpu_power_w = gpu.read()
                sample = {
                    "sampled_at": datetime.now(),
                    "elapsed_s": self.elapsed_s(),
                    "cpu_percent": psutil.cpu_percent(None),
                    "process_cpu_percent": process.cpu_percent(None),
                    "rss_mb": process.memory_info().rss / 2**20,
                    "ram_percent": psutil.virtual_memory().percent,
                    "gpu_util_percent": gpu_util,
                    "gpu_mem_mb": gpu_mem_mb,
                    "gpu_power_w": gpu_power_w,
                }
                with self._samples_lock:
                    self._samples.append(sample)
        finally:
            gpu.shutdown()

    # -- persistence ---------------------------------------------------------

    def finish(self, conn: duckdb.DuckDBPyConnection, status: str = "completed") -> None:
        """Stop sampling and write run + steps + samples + windows in one commit."""
        if not self.enabled or self._finished:
            return
        self._finished = True
        self.stop_sampling()
        with self._samples_lock:
            samples = list(self._samples)

        conn.execute(_TELEMETRY_DDL)
        conn.execute(
            "INSERT INTO telemetry_runs VALUES (?,?,?,?,?,?,?,?,?)",
            [
                self.run_id,
                self._match_id,
                self._package,
                self._started_at,
                datetime.now(),
                status,
                socket.gethostname(),
                self._device,
                self._settings_json,
            ],
        )
        if self._steps:
            conn.executemany(
                "INSERT INTO run_steps VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    [
                        self.run_id,
                        s["step_id"],
                        s["step"],
                        s["started_at"],
                        s["finished_at"],
                        s["start_elapsed_s"],
                        s["end_elapsed_s"],
                        s["duration_s"],
                        s["extra_json"],
                    ]
                    for s in self._steps
                ],
            )
        if samples:
            conn.executemany(
                "INSERT OR IGNORE INTO resource_samples VALUES (?,?,?,?,?,?,?,?,?,?)",
                [
                    [
                        self.run_id,
                        s["sampled_at"],
                        s["elapsed_s"],
                        s["cpu_percent"],
                        s["process_cpu_percent"],
                        s["rss_mb"],
                        s["ram_percent"],
                        s["gpu_util_percent"],
                        s["gpu_mem_mb"],
                        s["gpu_power_w"],
                    ]
                    for s in samples
                ],
            )
        if self._frame_windows:
            conn.executemany(
                "INSERT INTO frame_timings VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [
                    [
                        self.run_id,
                        w["window_start"],
                        w["window_end"],
                        w["frames"],
                        w["substep"],
                        w["calls"],
                        w["total_s"],
                        w["mean_ms"],
                        w["max_ms"],
                        w["start_elapsed_s"],
                        w["end_elapsed_s"],
                    ]
                    for w in self._frame_windows
                ],
            )
        conn.commit()

    def log_summary(self) -> None:
        """Log an aligned per-step duration table for the finished run."""
        if not self.enabled:
            return
        total = self.elapsed_s()
        with self._samples_lock:
            n_samples = len(self._samples)
        width = max((len(s["step"]) for s in self._steps), default=4)
        lines = [
            f"Telemetry summary — run {self.run_id} ({self._package}, match {self._match_id}):"
        ]
        for s in self._steps:
            share = s["duration_s"] / total * 100 if total > 0 else 0.0
            lines.append(f"  {s['step']:<{width}}  {s['duration_s']:>9.2f}s  {share:>5.1f}%")
        lines.append(f"  {'total':<{width}}  {total:>9.2f}s")
        lines.append(
            f"  resource samples: {n_samples} @ {self._sample_interval_s:.1f}s"
            " — EDA: notebooks/pipeline_telemetry_eda.ipynb"
        )
        logger.info("%s", "\n".join(lines))

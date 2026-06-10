# ING-02: Decompose IngestionOrchestrator and make error handling explicit

| Field      | Value     |
|------------|-----------|
| Priority   | P2        |
| Effort     | L         |
| Package    | ingestion |
| Depends on | ING-01    |
| Blocks     | ING-05    |
| Status     | TODO      |

## Problem

`IngestionOrchestrator` in
`packages/ingestion/src/ingestion/orchestrator.py` (~lines 53–312 of a
469-line file) mixes detector construction, warmup, the frame-processing
loop, video writing, annotation, scoreboard OCR, and post-processing in one
class body. Error handling actively hides failures:

- Six `with contextlib.suppress(NotImplementedError):` blocks
  (~lines 254–299) run **per frame**, silently swallowing stage failures —
  a real bug inside a stage looks identical to "stub not yet ported".
- Four detector-init blocks (~lines 58–115) catch broad `except Exception`
  and only log a warning — corrupt weights or a real bug in an installed
  detector degrade silently to "stage disabled".
- Imports use awkward underscore module aliases (`_goal_detector_mod`,
  `_ball_mod`, … ~lines 29–36).

## Affected Files

- packages/ingestion/src/ingestion/orchestrator.py

## Proposed Approach

1. Extract the phases into private methods on the same class (one class, one
   file — no new framework): `_init_detectors()`, `_warmup()`,
   `_process_frame(frame) -> FrameState`, `_finalize()`. The public `run()`
   becomes a short sequence of these.
2. Replace the per-frame `contextlib.suppress(NotImplementedError)` blocks
   with **capability flags resolved once at init**: probe each stage once
   (module `AVAILABLE` constants / a guarded first call), log a single
   `logger.warning("stage %s not implemented — skipping", name)`, and skip
   via a boolean in the loop. No per-frame try/suppress, no silent
   swallowing.
3. Narrow detector-init exception handling: catch only the expected cases
   (`ImportError` for missing `[cv]` extras, `FileNotFoundError` for missing
   weights) and log with `exc_info=True`; let unexpected exceptions
   propagate.
4. Clean up the underscore module-alias imports — import modules under their
   natural names (`from ingestion.pipeline import detection`) and reference
   `detection.AVAILABLE` etc.
5. Preserve graceful-degradation semantics: the pipeline must still run with
   stages unimplemented/uninstalled — CI runs without torch and
   `test_pipeline_smoke.py` must stay green.

## Out of Scope

- Moving SQL (done in ING-01).
- A stage-registry/plugin framework — explicitly excluded for this POC.
- Touching `visualization/` signatures (ING-05).

## Acceptance Criteria

- [ ] Zero `contextlib.suppress` in `orchestrator.py`.
- [ ] Zero broad `except Exception` without either re-raise or
      `exc_info` logging plus a narrow, named expected-failure reason.
- [ ] Each method under ~50 lines; `run()` reads as a phase sequence.
- [ ] A skipped stage is logged exactly once per run, not per frame.
- [ ] Smoke test passes in an environment without torch installed.

## Verification

```bash
make lint && make typecheck
cd packages/ingestion && uv run pytest -m "not integration"
```

## Notes

- The uncommitted working-tree state already changed the per-frame log
  interval to every 100 frames — keep that.
- Warmup currently samples frames without the configured stride
  (~lines 166 vs 205); if you touch that loop, either apply the stride or
  leave a comment stating it's intentional.

# ING-04: Make scoreboard OCR and court mapping failures explicit and configurable

| Field      | Value     |
|------------|-----------|
| Priority   | P2        |
| Effort     | M         |
| Package    | ingestion |
| Depends on | none      |
| Blocks     | none      |
| Status     | TODO      |

## Problem

- `packages/ingestion/src/ingestion/scoreboard_ocr.py` (~lines 31–34)
  hard-codes the scoreboard ROI (X/Y/WIDTH/HEIGHT) and the Tesseract config
  string as module constants — the comment itself calls them a placeholder.
  Different camera setups require editing source code.
- `_parse_reading()` (~lines 78–92) returns `None` on any unparseable OCR
  output with no logging — when scores aren't extracted there is zero
  diagnostic signal.
- `packages/ingestion/src/ingestion/pipeline/court.py`:
  `CourtMapper.from_keypoints()` / `from_file()` (~lines 123–170) return
  `None` silently on failure, and no homography sanity check exists — a bad
  calibration file silently produces nonsense court coordinates.
  `_BOUNDARY_TOLERANCE = 2.0` (~line 35) is an unexplained magic number.

## Affected Files

- packages/ingestion/src/ingestion/scoreboard_ocr.py
- packages/ingestion/src/ingestion/pipeline/court.py
- packages/ingestion/src/ingestion/config.py
- packages/ingestion/tests/test_scoreboard_ocr.py (extend)
- packages/ingestion/tests/ (new court-mapper validation tests)

## Proposed Approach

1. Move the scoreboard ROI values and the Tesseract config string into
   `IngestionSettings` (`config.py`, pydantic-settings with `WELS_` prefix),
   keeping the current values as defaults. The OCR module reads them from
   settings instead of module constants. Document the existing
   `TESSERACT_CMD` env-var override in the module docstring.
2. OCR parse failures: log at DEBUG per frame (with the raw OCR text), keep a
   counter, and emit one WARNING summary at end of run
   ("N of M scoreboard frames unparseable") — no per-frame WARNING spam, no
   silence. If the cropped ROI is degenerate (empty/all-black), log that too.
3. `CourtMapper` factories: every `return None` is preceded by a
   `logger.warning` naming the reason (fewer than 4 keypoints, file
   missing/corrupt, degenerate homography).
4. Add `_validate_homography(H)` in `court.py`: reject singular /
   ill-conditioned matrices (determinant ≈ 0, extreme condition number) and
   homographies that map the court corners wildly outside plausible bounds;
   on failure return `None` with a warning.
5. Rename the boundary tolerance to `COURT_BOUNDARY_TOLERANCE_M = 2.0` with a
   comment, or promote it to settings if you find it being tuned.
6. Extend `tests/test_scoreboard_ocr.py` for the configurable ROI; add tests
   that a degenerate homography (e.g. collinear points) yields `None`.

## Out of Scope

- ROI auto-detection or OCR quality improvements — feature work.
- Orchestrator changes (ING-02).

## Acceptance Criteria

- [ ] No hard-coded ROI/Tesseract literals in function bodies; defaults live
      in `IngestionSettings`.
- [ ] Every `return None` in `CourtMapper` factories is preceded by a logged
      reason.
- [ ] Degenerate homographies are rejected with a warning.
- [ ] OCR runs emit exactly one summary warning when parses failed.
- [ ] New/extended tests pass; all existing tests pass.

## Verification

```bash
make lint && make typecheck
cd packages/ingestion && uv run pytest -m "not integration"
```

## Notes

- The working tree already added cross-platform Tesseract path detection in
  `scoreboard_ocr.py` — keep it; just document the env var.
- Keep `pipeline/court.py` pure (no file I/O beyond the existing calibration
  file load, no DB).

# ML-03: Extract scene aggregation as a pure function + scoring tests + threshold consolidation

| Field      | Value  |
|------------|--------|
| Priority   | P2     |
| Effort     | M      |
| Package    | ml     |
| Depends on | ML-02 (same file) |
| Blocks     | none   |
| Status     | TODO   |

## Problem

- `_aggregate_formation_scenes` in `packages/ml/src/ml/scoring.py`
  (~lines 352–443) contains an inline run-length-encoding state machine
  (`run_start`, `run_end`, `run_formation` mutated in a loop) tangled with
  DuckDB reads/writes — the algorithm cannot be unit-tested without a
  database.
- Tuning thresholds are split across files:
  `analysis/formation.py` ~lines 26–29 (`_DEFENSIVE_DEPTH`,
  `_OFFENSIVE_DEPTH`, `_COMPACT_Y_SPREAD`, `_MIN_PLAYERS`) and `scoring.py`
  ~lines 38–43 (`_FORMATION_STRIDE`, `_MIN_SCENE_FRAMES`).
- `scoring.py` has **no tests at all** (formation and possession analysis
  already have `test_formation.py` / `test_possession.py`).

## Affected Files

- packages/ml/src/ml/scoring.py
- packages/ml/src/ml/analysis/scenes.py (new)
- packages/ml/src/ml/analysis/formation.py
- packages/ml/src/ml/config.py
- packages/ml/tests/test_scenes.py (new)

## Proposed Approach

1. Extract the run-length logic into a pure function in
   `analysis/scenes.py`:

   ```python
   def aggregate_scenes(
       rows: list[FormationRow], fps: float, min_scene_frames: int,
   ) -> list[Scene]: ...
   ```

   (`FormationRow` from ML-02; `Scene` as a small NamedTuple/dataclass.)
   `_aggregate_formation_scenes` in `scoring.py` becomes: read rows → call
   `aggregate_scenes` → write rows.
2. Add `tests/test_scenes.py` covering: empty input, a single run, runs
   shorter than `min_scene_frames` (dropped), alternating labels, and stride
   gaps between consecutive frame ids.
3. Promote `_FORMATION_STRIDE` and `_MIN_SCENE_FRAMES` to `MLSettings`
   fields in `config.py` (they are genuine tuning knobs, overridable via
   `WELS_` env vars). Keep the `formation.py` geometry thresholds as named
   module constants, but gather them under one commented "Tuning knobs"
   section so they're documented in a single place.
4. Verify output parity: for a fixture match (reuse the ML-02 golden
   fixture), `possession_phases`-adjacent scene rows are identical before and
   after.

## Out of Scope

- Changing aggregation behavior (scene boundaries, minimum lengths).
- Forcing geometry constants (court dimensions, zone depths) into
  pydantic-settings — explicitly a non-goal for the POC.

## Acceptance Criteria

- [ ] `aggregate_scenes` is importable and tested with zero DB setup
      (per the "analysis/ is pure functions" convention).
- [ ] `scoring.py` no longer contains the run-length state machine.
- [ ] `_FORMATION_STRIDE` / `_MIN_SCENE_FRAMES` configurable via `MLSettings`.
- [ ] ml-package pytest count increases (new test module); all tests pass.
- [ ] Scene output rows identical for the fixture match.

## Verification

```bash
make lint && make typecheck
cd packages/ml && uv run pytest -m "not integration"
```

## Notes

- Land after ML-02 (same file, and it provides `FormationRow` and the golden
  fixture).

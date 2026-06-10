# ING-03: Fix clustering encapsulation and feature-vector index contract

| Field      | Value     |
|------------|-----------|
| Priority   | P2        |
| Effort     | M         |
| Package    | ingestion |
| Depends on | none      |
| Blocks     | none      |
| Status     | TODO      |

## Problem

- `packages/ingestion/src/ingestion/pipeline/team.py` (~lines 154–157)
  reaches into private attributes of `ClusteringEngine`
  (`self._engine._scaler`, `self._engine._features_scaled`) — encapsulation
  break that couples `TeamClassifier` to clustering internals.
- `packages/ingestion/src/ingestion/pipeline/clustering.py` (~lines 37–44)
  indexes into the 21-element feature array with magic positional indices
  (`_IDX_WHITE = 6`, `_IDX_DARK = 7`, …) that must silently stay in sync with
  the output order of `pipeline/feature_extractor.py`. Reordering the
  extractor breaks team classification with no error.
- `clustering.py` (~line 373/403) has a broad `except Exception` around
  K-Means without logging the failure reason.

## Affected Files

- packages/ingestion/src/ingestion/pipeline/team.py
- packages/ingestion/src/ingestion/pipeline/clustering.py
- packages/ingestion/src/ingestion/pipeline/feature_extractor.py
- packages/ingestion/tests/ (new/extended test)

## Proposed Approach

1. Add public methods/properties on `ClusteringEngine` for what `team.py`
   actually needs (e.g. `transform(features) -> np.ndarray` applying the
   fitted scaler, and/or a `scaled_features` property). Replace the
   `_engine._scaler` / `_features_scaled` accesses with them.
2. Define the feature layout **once** in `feature_extractor.py` as named
   index constants (module-level `int` constants or an `IntEnum`, plus slices
   where ranges are used) and `FEATURE_DIM = 21`. Import these in
   `clustering.py`; delete the local `_IDX_*` duplicates.
3. Add a runtime assertion (or validation at the clustering entry point) that
   incoming feature vectors have length `FEATURE_DIM`.
4. Add a unit test pinning the contract: extractor output length equals
   `FEATURE_DIM`, and the named indices point at the semantically correct
   slots (e.g. construct a synthetic crop where the white-fraction is known
   and assert the indexed value responds).
5. In the K-Means failure path, log the exception (`logger.warning(...,
   exc_info=True)`) before returning the fallback.

## Out of Scope

- Changing the feature set or clustering algorithm.
- Orchestrator changes (ING-02).

## Acceptance Criteria

- [ ] No `_`-prefixed attribute of another object accessed anywhere in
      `pipeline/`.
- [ ] No bare integer feature indices in `clustering.py`; all come from the
      shared layout definition.
- [ ] New test fails if the feature layout drifts (verified by temporarily
      reordering two fields locally).
- [ ] K-Means failures are logged with reason.

## Verification

```bash
make lint && make typecheck
cd packages/ingestion && uv run pytest -m "not integration"
```

## Notes

- `pipeline/` modules are pure functions/classes by convention — keep the new
  accessors free of I/O.
- These tests must run without torch (CI installs no `[cv]` extras).

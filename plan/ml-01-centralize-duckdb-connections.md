# ML-01: Centralize DuckDB reads in data/features.py; stop per-prediction connections

| Field      | Value  |
|------------|--------|
| Priority   | P1     |
| Effort     | M      |
| Package    | ml     |
| Depends on | none   |
| Blocks     | ML-02  |
| Status     | TODO   |

## Problem

- `ActionInference.predict()` in `packages/ml/src/ml/inference.py`
  (~lines 35–49) opens a **new read-only DuckDB connection on every call**
  (~line 47). `scoring.py` calls it once per ball-carrier frame — hundreds to
  thousands of connection open/close cycles per match.
- `data/dataset.py` (~lines 33–51) and `cli_formation.py` (~lines 67–74) also
  open ad-hoc connections and carry their own SQL, violating the CLAUDE.md
  rule: "`data/features.py` contains all DuckDB read queries; keep SQL out of
  other modules."

## Affected Files

- packages/ml/src/ml/inference.py
- packages/ml/src/ml/data/features.py
- packages/ml/src/ml/data/dataset.py
- packages/ml/src/ml/cli_formation.py
- packages/ml/src/ml/scoring.py (call site)
- packages/ml/src/ml/cli.py (entry point, connection ownership)

## Proposed Approach

1. Make connections **caller-owned**: change `ActionInference.predict()` (and
   any helper that currently opens its own connection) to accept
   `conn: duckdb.DuckDBPyConnection`. `MatchScorer` already holds a
   connection — pass it through. Alternative (only if signatures get
   unwieldy): give `ActionInference` an optional long-lived read-only
   connection opened in `__init__` with an explicit `close()` /
   context-manager; prefer the parameter form.
2. Move any literal SQL in `dataset.py` and `cli_formation.py` into named
   functions in `data/features.py` (taking a connection as first argument).
   Those modules call the functions with a connection obtained **once** at
   entry-point level (`cli.py` / `cli_formation.py` main functions).
3. Update `scoring.py` and `cli.py` call sites accordingly.

## Out of Scope

- The formation-classification query batching (ML-02 — same file,
  do not touch `_classify_formations` here beyond the connection plumbing).
- Connection pooling or async.

## Acceptance Criteria

- [ ] Exactly one read connection is opened per `wels-score` run.
- [ ] `grep -rn "duckdb.connect\|open_readonly" packages/ml/src/ml` hits only
      `data/features.py`, `storage/schema.py`, and CLI entry points.
- [ ] No literal SQL outside `data/features.py` and `storage/`.
- [ ] Existing ML tests pass unchanged.

## Verification

```bash
make lint && make typecheck
cd packages/ml && uv run pytest -m "not integration"
```

## Notes

- ML unit tests need torch but no GPU; use `WELS_DEVICE=cpu` locally if
  needed.
- ML-02 and ML-03 edit `scoring.py` next; land this first.

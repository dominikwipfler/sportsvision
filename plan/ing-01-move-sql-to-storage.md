# ING-01: Move raw SQL out of orchestrator and goal_detector into storage/

| Field      | Value     |
|------------|-----------|
| Priority   | P2        |
| Effort     | M         |
| Package    | ingestion |
| Depends on | none      |
| Blocks     | ING-02    |
| Status     | TODO      |

## Problem

Raw SQL is embedded outside the storage layer, although the architecture
designates `storage/` as the DB layer for the ingestion package:

- `packages/ingestion/src/ingestion/orchestrator.py` — match-row writes
  (~lines 179, 215) and post-processing UPDATE statements (~lines 410–469).
- `packages/ingestion/src/ingestion/goal_detector.py` — reads (~lines 42–52)
  and writes (~lines 105–117).
- `packages/ingestion/src/ingestion/storage/writer.py` line ~14 hard-codes
  `_BATCH_SIZE = 500` with no named rationale.

Schema changes currently require hunting SQL across three files.

## Affected Files

- packages/ingestion/src/ingestion/orchestrator.py
- packages/ingestion/src/ingestion/goal_detector.py
- packages/ingestion/src/ingestion/storage/queries.py (new) or storage/writer.py (extend)
- packages/ingestion/src/ingestion/storage/writer.py
- packages/ingestion/tests/test_storage.py

## Proposed Approach

1. Create `storage/queries.py` (or extend `writer.py` if more natural) with a
   named function per inline SQL block, e.g. `upsert_match(conn, ...)`,
   `finalize_match_metadata(conn, match_id, ...)` (the post-processing
   UPDATEs), `load_score_timeline(conn, match_id)`,
   `write_goal_events(conn, ...)`. Functions take an existing connection plus
   typed parameters — they do not open connections themselves.
2. Replace the inline SQL in `orchestrator.py` and `goal_detector.py` with
   calls to these functions. After this ticket, no
   `conn.execute("...literal SQL...")` exists outside `storage/`.
3. Promote the writer batch size to a module constant `FRAME_BATCH_SIZE = 500`
   (or an `IngestionSettings` field if `config.py` already carries similar
   tuning knobs) with a short comment.
4. Extend `tests/test_storage.py` to cover the new functions against a
   tmp-path DuckDB (the existing storage tests show the pattern; they need
   only `duckdb` + `numpy`, no torch).

## Out of Scope

- Restructuring the orchestrator itself (ING-02).
- Changing any query semantics or schema.

## Acceptance Criteria

- [ ] `grep -rn "execute(" packages/ingestion/src/ingestion --include="*.py" | grep -v storage/`
      shows no literal SQL outside `storage/`.
- [ ] Batch size is a named constant/setting, not an inline literal.
- [ ] Behavior unchanged (same rows written for the same inputs).
- [ ] New storage tests cover every extracted function; all tests pass.

## Verification

```bash
make lint && make typecheck
cd packages/ingestion && uv run pytest -m "not integration"
```

## Notes

- CI installs ingestion **without** the `[cv]` extras — keep the new
  storage code importable without torch/ultralytics.
- ING-02 edits `orchestrator.py` next; land this first.

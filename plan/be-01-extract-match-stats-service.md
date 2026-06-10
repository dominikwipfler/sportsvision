# BE-01: Extract match-stats service and deduplicate heatmap SQL

| Field      | Value        |
|------------|--------------|
| Priority   | P1           |
| Effort     | L            |
| Package    | backend      |
| Depends on | none         |
| Blocks     | BE-02, BE-03 |
| Status     | TODO         |

## Problem

`get_match_stats` in `packages/backend/src/backend/routes/matches.py` (roughly
lines 272–506) is a ~235-line route handler that executes 20+ DuckDB queries
inline and interleaves data access, zone classification, heatmap assembly, and
response formatting. Specific issues:

- Lines ~386–459 contain four near-identical zone-classification queries
  (left/right court half × aggregate/by-team) with the zone thresholds
  (`court_x < 7`, `12`, `20`, `28`, `> 33`) copy-pasted into each. A change to
  zone boundaries must be made in 4+ places in sync.
- Magic numbers are inline: `THUMBNAIL_FRAME_INDEX = 42` (line ~18, no comment
  on why frame 42), zone labels and their order are hard-coded mid-function.
- The statistics computation cannot be tested or reused without going through
  the HTTP layer.

## Affected Files

- packages/backend/src/backend/routes/matches.py
- packages/backend/src/backend/services/stats.py (new — create `services/` package with `__init__.py`)
- packages/backend/tests/ (new or extended test module)

## Proposed Approach

1. Create `packages/backend/src/backend/services/stats.py` with one public
   function `compute_match_stats(match_id: str) -> dict` that returns the
   exact same dict shape the route returns today. (Pydantic typing of the
   response comes later in BE-03 — do not change the shape here.)
2. Move each logical block of the current handler into private helpers inside
   the service: `_detection_rates(...)`, `_possession(...)`,
   `_player_stats(...)`, `_heatmaps(...)`. Use the existing `query_duckdb()`
   helper for all reads — do not open connections directly.
3. Replace the four zone-classification queries with **one** parameterized
   query (or one query-building helper) driven by module-level constants:
   `ZONE_X_THRESHOLDS = (7, 12, 20, 28, 33)` and a single zone-label mapping.
   The four variants become calls with parameters (side, group-by-team).
4. Move `THUMBNAIL_FRAME_INDEX` and any other inline magic numbers to named
   module-level constants with a one-line comment explaining the value.
5. Shrink the route handler to: validate match exists → call
   `compute_match_stats` → return. Target under ~25 lines.
6. Add a pytest that runs `compute_match_stats` against a small fixture DuckDB
   (create tables with a handful of frames/players in a tmp-path DB) and
   asserts the response dict structure. If a test fixture/conftest pattern
   already exists in `packages/backend/tests/`, follow it.

## Out of Scope

- Changing the JSON response shape in any way (BE-03 adds Pydantic models).
- Changing `query_duckdb()` error behavior (BE-02).
- Performance optimization beyond removing the duplicated queries.

## Acceptance Criteria

- [ ] `get_match_stats` route handler body is under ~25 lines.
- [ ] Zone thresholds and zone labels are each defined exactly once.
- [ ] JSON response shape is identical to before (assert against a captured
      fixture in the new test).
- [ ] No DuckDB queries remain inside `routes/matches.py` for the stats path.
- [ ] New service test passes; all existing tests pass.

## Verification

```bash
make lint && make typecheck
cd packages/backend && uv run pytest -m "not integration"
```

## Notes

- CLAUDE.md backend convention: routes are thin modules; this ticket
  introduces the first `services/` module — keep it dependency-free apart from
  `db.py` and stdlib.
- BE-02 and BE-03 edit the same file; this ticket must land first.

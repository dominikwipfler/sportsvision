# BE-02: Unify DuckDB access and make "DB unavailable" explicit

| Field      | Value                          |
|------------|--------------------------------|
| Priority   | P1                             |
| Effort     | M                              |
| Package    | backend                        |
| Depends on | BE-01 (same-file ordering)     |
| Blocks     | BE-03; pairs with FE-01        |
| Status     | TODO                           |

## Problem

- `query_duckdb()` in `packages/backend/src/backend/db.py` (lines ~22–37)
  silently returns `[]` when the database file is missing, locked, or raises —
  so the frontend cannot distinguish "no data" from "database unavailable",
  and `get_match_stats` turns a locked DB into a 404.
- `delete_match` in `packages/backend/src/backend/routes/matches.py`
  (lines ~239–244) bypasses the helper entirely with its own
  `duckdb.connect(...)` + manual `try/finally` — a second, divergent
  connection-handling pattern.
- Line ~266 of the same function swallows a `ValueError` (from
  `Path.is_relative_to` edge cases) with a bare `pass` and no logging — a
  match can appear deleted while its video file was never cleaned up.

## Affected Files

- packages/backend/src/backend/db.py
- packages/backend/src/backend/app.py
- packages/backend/src/backend/routes/matches.py (delete_match, ~lines 213–269)
- packages/backend/tests/ (new test for the 503 path)

## Proposed Approach

1. In `db.py`, introduce `class DatabaseUnavailableError(Exception)`.
   `query_duckdb()` raises it for missing-file / locked / IO failure cases
   instead of returning `[]`. Keep the existing Windows lock-detection logic,
   but surface the condition instead of hiding it.
2. Add an `execute_write(query: str, params: ...)` helper in `db.py` that
   opens a writable connection in a context-managed way; refactor
   `delete_match` to use it and delete the manual `try/finally` block.
3. Register a FastAPI exception handler in `app.py` mapping
   `DatabaseUnavailableError` → HTTP 503 with
   `{"detail": "database unavailable"}`.
4. Replace the bare `except ValueError: pass` with a
   `logger.warning(...)` that names the path and explains the guarded edge
   case.
5. Audit every `query_duckdb` call site (routes/matches.py, other route
   modules) — after this change an empty list genuinely means "no rows", so
   remove any defensive workarounds that assumed it could mean "DB down".
6. Add a test: monkeypatch the settings DuckDB path to a nonexistent file and
   assert the stats endpoint returns 503 (not 404, not 200-with-empty).

## Out of Scope

- Frontend handling of the new 503 (FE-01 / FE-04).
- Connection pooling or caching.

## Acceptance Criteria

- [ ] No code path returns `[]` to mask an unavailable database.
- [ ] Stats endpoint returns 503 (not 404) when the DB file is missing/locked.
- [ ] `delete_match` uses the shared write helper; no manual
      `duckdb.connect` + `try/finally` in route modules.
- [ ] No bare `except ...: pass` remains in the backend package.
- [ ] New 503 test passes; all existing tests pass.

## Verification

```bash
make lint && make typecheck
cd packages/backend && uv run pytest -m "not integration"
```

## Notes

- Behavior change (intentional): clients previously receiving empty data
  during ingestion-induced DB locks will now receive 503. The frontend
  `ApiError` handling from FE-01 consumes this — land in the same wave or
  accept the transitional behavior.

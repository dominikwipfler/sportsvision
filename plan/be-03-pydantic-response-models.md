# BE-03: Populate models.py with Pydantic response models

| Field      | Value        |
|------------|--------------|
| Priority   | P3           |
| Effort     | M            |
| Package    | backend      |
| Depends on | BE-01, BE-02 |
| Blocks     | none         |
| Status     | TODO         |

## Problem

`packages/backend/src/backend/models.py` is empty (1 line) although CLAUDE.md
designates it for "Pydantic domain models" and the route convention says
"Use Pydantic v2 models in models.py or a local schemas.py". Route responses
are untyped dicts; the frontend mirrors the shapes by hand in
`packages/frontend/src/app/components/api.ts`. There is no OpenAPI schema
worth the name, and shape drift between backend and frontend goes unnoticed.

## Affected Files

- packages/backend/src/backend/models.py
- packages/backend/src/backend/routes/matches.py
- packages/backend/src/backend/routes/*.py (every GET route module)
- packages/backend/src/backend/services/stats.py (from BE-01)

## Proposed Approach

1. Define Pydantic v2 models in `models.py` mirroring the **existing** JSON
   shapes exactly. Use the frontend interfaces in
   `packages/frontend/src/app/components/api.ts` (lines ~1–61) as the source
   of truth for field names. Expected models (adjust to actual responses):
   `MatchMeta`, `MatchStats`, `PlayerStat`, `HeatmapZone`,
   `ScoreboardReading`, `GoalEvent`, `FormationSummary`, `FormationScene`.
2. Add `response_model=` to each GET route decorator (and typed return
   annotations on the handlers).
3. Have `compute_match_stats` (BE-01) return the typed model; routes return it
   directly.
4. Do **not** rename any field — this is a typing layer only. Existing tests
   passing unchanged is the proof that shapes were preserved.

## Out of Scope

- Request-body models beyond what already exists.
- Sharing types with the frontend (codegen) — out of scope for a POC.
- Any field renaming or response reshaping.

## Acceptance Criteria

- [ ] Every GET route has a `response_model`.
- [ ] `models.py` contains the domain models; no response-shaped dicts are
      hand-built in route modules.
- [ ] OpenAPI docs (`/docs`) render the schemas.
- [ ] All existing tests pass unchanged.

## Verification

```bash
make lint && make typecheck
cd packages/backend && uv run pytest -m "not integration"
```

## Notes

- Pydantic v2 syntax (`model_config`, `Field`), per the repo's stack.
- If a response contains genuinely dynamic keys (e.g. zone-name → count
  mappings), `dict[str, int]` fields are acceptable — don't force enums.

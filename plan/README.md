# WELS Refactoring Plan

One ticket per file, format defined in [_TEMPLATE.md](_TEMPLATE.md). Each ticket
is independently executable by an agent in a single session. Read the ticket's
**Depends on** field before starting; do not start a ticket whose dependencies
are not merged.

**Standing rules for every ticket:**

- Scope is **code only** — no repo-structure or infrastructure changes.
- Changes are **behavior-preserving** unless the ticket explicitly says
  otherwise (e.g. an error that was silent becomes logged or an HTTP status
  changes — always called out in Acceptance Criteria).
- Every ticket must leave `make lint`, `make typecheck`, `make test`
  (and `make build-frontend` for frontend tickets) green.
- Follow the conventions in `CLAUDE.md` (pure `pipeline/` and `analysis/`
  modules, SQL ownership per package, theme variables on the frontend, …).

## Index

| ID     | Title                                              | Pkg       | Pri | Effort | Depends on          |
|--------|----------------------------------------------------|-----------|-----|--------|---------------------|
| BE-01  | Extract match-stats service + heatmap SQL dedup    | backend   | P1  | L      | —                   |
| BE-02  | Unify DB access + explicit DB-unavailable contract | backend   | P1  | M      | BE-01               |
| BE-03  | Pydantic response models in models.py              | backend   | P3  | M      | BE-01, BE-02        |
| ING-01 | Move raw SQL into storage/                         | ingestion | P2  | M      | —                   |
| ING-02 | Decompose orchestrator + explicit error handling   | ingestion | P2  | L      | ING-01              |
| ING-03 | Clustering encapsulation + feature index contract  | ingestion | P2  | M      | —                   |
| ING-04 | OCR + court mapper failure modes & config          | ingestion | P2  | M      | —                   |
| ING-05 | Visualization dataclasses + typing cleanup         | ingestion | P3  | M      | ING-02              |
| ML-01  | Centralize DuckDB connections (features.py)        | ml        | P1  | M      | —                   |
| ML-02  | FormationClassifier protocol + batch loading       | ml        | P1  | L      | ML-01               |
| ML-03  | Pure scene aggregation + scoring tests             | ml        | P2  | M      | ML-02               |
| FE-01  | API client + single backend-URL resolution         | frontend  | P1  | M      | —                   |
| FE-02  | Dedupe EditableField + generateMockAnalysis        | frontend  | P2  | M      | —                   |
| FE-03  | Unified polling hooks                              | frontend  | P2  | M      | FE-01               |
| FE-04  | Split AnalysisResults.tsx                          | frontend  | P2  | L      | FE-01, FE-02, FE-03 |
| FE-05  | Split Dashboard.tsx                                | frontend  | P2  | M      | FE-01, FE-02, FE-03 |
| FE-06  | Theme tokens + dead code + dep hygiene             | frontend  | P3  | S      | FE-04, FE-05        |
| FE-07  | ErrorBoundary                                      | frontend  | P2  | S      | —                   |

## Suggested execution order

Tickets within a wave touch disjoint files and can run in parallel.

- **Wave 1:** BE-01, ING-01, ING-03, ING-04, ML-01, FE-01, FE-02, FE-07
- **Wave 2:** BE-02, ING-02, ML-02, FE-03
- **Wave 3:** BE-03, ING-05, ML-03, FE-04, FE-05
- **Wave 4:** FE-06

Same-file chains that force this ordering:

- `packages/backend/src/backend/routes/matches.py`: BE-01 → BE-02 → BE-03
- `packages/ingestion/src/ingestion/orchestrator.py`: ING-01 → ING-02 → ING-05
- `packages/ml/src/ml/scoring.py`: ML-01 → ML-02 → ML-03
- frontend god components: FE-01/02/03 → FE-04/FE-05 → FE-06

**Cross-package note:** BE-02 changes the stats endpoint failure mode (silent
`[]` → HTTP 503). FE-01 introduces the `ApiError` handling that consumes it.
Land BE-02 and FE-01 in the same wave, or accept the transitional behavior
(frontend treats 503 like any failed fetch until FE-04 adds the dedicated UI
state).

## Non-goals (deliberately excluded)

1. **Repo-wide purge of all ~38 `# type: ignore`** — churn with low ROI for a
   POC; tickets remove ignores only in files they already touch (see ING-05).
2. **Removing `react-router` despite being unused** — CLAUDE.md explicitly
   anticipates introducing it ("or introduce react-router (already installed)").
3. **Removing `tailwind-merge`** — it is load-bearing in
   `packages/frontend/src/app/components/ui/utils.ts` (`cn()` helper).
4. **Frontend unit-test infrastructure (vitest/RTL)** — the CI gate is
   `pnpm build` by convention; standing up a test toolchain is infra-adjacent.
5. **react-query / SWR / ky / axios adoption** — the in-flight dedup cache in
   `api.ts` is adequate for a POC; a data-fetching framework is premature.
6. **Generic pipeline/stage framework for the orchestrator** — ING-02 extracts
   methods only; abstracting a fixed 6-stage pipeline is premature.
7. **Repository/ORM abstraction over DuckDB** — named query functions per
   package convention suffice.
8. **Deleting `generateMockAnalysis` outright** — the mock fallback is still
   the UX when scoring data is absent; FE-02 only deduplicates and types it.
9. **Scoreboard OCR ROI auto-detection / better OCR** — feature work, not
   refactoring; ING-04 only makes the placeholder configurable and failures
   visible.
10. **Backend response caching / stats-endpoint perf work** — single-user POC
    over a local DuckDB file; no evidence of need.
11. **Forcing every magic number into pydantic-settings** — only genuine tuning
    knobs (OCR ROI, formation stride, scene length) are promoted to config;
    geometry constants (court 40 m, zone bands) stay as named module constants.

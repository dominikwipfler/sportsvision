# FE-02: Deduplicate EditableField and generateMockAnalysis

| Field      | Value        |
|------------|--------------|
| Priority   | P2           |
| Effort     | M            |
| Package    | frontend     |
| Depends on | none         |
| Blocks     | FE-04, FE-05 |
| Status     | TODO         |

## Problem

- `EditableField` exists **three times**: `Dashboard.tsx:62-122`,
  `AnalysisResults.tsx:117-173` (light variant), and
  `AnalysisResults.tsx:175-231` (dark variant). ~95% identical inline-edit
  state machines; differences are CSS classes and one fallback nuance
  (`draft.trim()` vs `draft.trim() || value`).
- `generateMockAnalysis` exists **twice**: `App.tsx:81-147` (typed
  `AnalysisData`) and `Dashboard.tsx:124-190` (typed `any`). ~70 lines each,
  identical content.
- The `AnalysisData` type lives in `App.tsx`, forcing the duplication and the
  `any` in Dashboard's `onViewMatch: (matchId: string, data: any, ...) => void`
  (Dashboard.tsx:11).

## Affected Files

- packages/frontend/src/app/components/EditableField.tsx (new)
- packages/frontend/src/app/lib/mockAnalysis.ts (new)
- packages/frontend/src/app/types.ts (new — shared `AnalysisData` and friends)
- packages/frontend/src/app/App.tsx
- packages/frontend/src/app/components/Dashboard.tsx
- packages/frontend/src/app/components/AnalysisResults.tsx

## Proposed Approach

1. Diff the three `EditableField` variants. Extract one
   `components/EditableField.tsx` whose props cover the union of behavior —
   e.g. `variant?: 'light' | 'dark'` (or a `className` pass-through) and an
   explicit `allowEmpty`/fallback prop for the `draft.trim()` difference.
   Replace all three definitions with imports; visually verify both contexts.
2. Move the `AnalysisData` type (and any types it references) from `App.tsx`
   to `src/app/types.ts`; export and import everywhere it's used.
3. Move `generateMockAnalysis` to `src/app/lib/mockAnalysis.ts`, typed as
   `(...) => AnalysisData`. Delete the `any`-typed Dashboard copy; both call
   sites (`App.tsx:181`, `Dashboard.tsx:532`) import the shared one.
4. Fix `onViewMatch`'s `data: any` to `data: AnalysisData`.

## Out of Scope

- Deleting the mock entirely — it is still the fallback UX when scoring data
  is absent.
- Splitting the god components (FE-04/FE-05).
- Input validation on the field (nice-to-have; note it, don't build it).

## Acceptance Criteria

- [ ] Exactly one `EditableField` definition; one `generateMockAnalysis`.
- [ ] Zero `any` in the moved/touched code.
- [ ] `pnpm build` clean.
- [ ] Manual smoke: renaming a match works from both Dashboard and
      AnalysisResults, with unchanged appearance in each.

## Verification

```bash
make lint && make typecheck && make build-frontend
```

## Notes

- FE-04/FE-05 shrink the files this ticket edits — land this first so the
  extracted pieces import the shared components from day one.

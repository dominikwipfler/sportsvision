# FE-05: Split Dashboard.tsx (725 lines)

| Field      | Value               |
|------------|---------------------|
| Priority   | P2                  |
| Effort     | M                   |
| Package    | frontend            |
| Depends on | FE-01, FE-02, FE-03 |
| Blocks     | FE-06               |
| Status     | TODO                |

## Problem

`packages/frontend/src/app/components/Dashboard.tsx` is a 725-line secondary
god component: match-list rendering with search/sort/filter, inline editing,
delete-confirmation dialog, status badge logic, a match cache via `useRef`,
and 11+ `useState`/`useRef` hooks. Additional issues:

- `onViewMatch: (matchId: string, data: any, fileName: string) => void`
  (line ~11) — `any`-typed callback (typed in FE-02's shared types).
- `loadMatches`/`handlePatch` `useCallback` dependency chain is fragile
  (lines ~312–335).
- `getTeamColor` (lines ~192–202) appears to have no callers — dead code
  (confirm with grep; if dead, FE-06 deletes it — just don't carry it into
  extracted components).

## Affected Files

- packages/frontend/src/app/components/Dashboard.tsx
- packages/frontend/src/app/components/dashboard/ (new directory:
  MatchCard.tsx, MatchList.tsx, StatusBadge.tsx, DeleteMatchDialog.tsx, …)
- packages/frontend/src/app/App.tsx (callback typing)

## Proposed Approach

1. Same recipe as FE-04: lift the in-file pieces into
   `components/dashboard/` — `StatusBadge`, the match card markup
   (`MatchCard`), the list + empty state (`MatchList`), the delete
   confirmation dialog. Typed props, no redesign.
2. Type `onViewMatch` with the shared `AnalysisData` type from FE-02 and the
   match metadata type from `api.ts`.
3. Status updates flow through the FE-03 hooks
   (`useEventSourceWithFallback` / `usePolling`) instead of the inline
   EventSource block.
4. While extracting, settle the `useCallback` chain: give `loadMatches` a
   correct dependency array (or move it into a custom `useMatches` hook
   alongside the cache `useRef`) so `handlePatch` doesn't depend on a
   perpetually-fresh function identity.
5. Target `Dashboard.tsx` under ~250 lines (container: state orchestration +
   composition).

## Out of Scope

- Color/token changes and dead-code deletion (FE-06).
- Search/sort behavior changes.

## Acceptance Criteria

- [ ] `Dashboard.tsx` under ~250 lines.
- [ ] Zero `any` in the Dashboard component tree.
- [ ] Extracted components have typed props interfaces.
- [ ] `pnpm build` clean; manual smoke: list, search, sort, rename, delete
      flows unchanged.

## Verification

```bash
make lint && make typecheck && make build-frontend
```

## Notes

- FE-02 provides the shared `EditableField` and types; FE-03 provides the
  status hooks — both must land first.

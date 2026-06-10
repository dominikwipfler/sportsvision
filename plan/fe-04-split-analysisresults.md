# FE-04: Split AnalysisResults.tsx (1778 lines) into feature components

| Field      | Value               |
|------------|---------------------|
| Priority   | P2                  |
| Effort     | L                   |
| Package    | frontend            |
| Depends on | FE-01, FE-02, FE-03 |
| Blocks     | FE-06               |
| Status     | TODO                |

## Problem

`packages/frontend/src/app/components/AnalysisResults.tsx` is a 1778-line god
component:

- 8 `useState` hooks (realStats, formationSummary, displayName, teamAName,
  teamBName, heatmapMode, showUnassignedInHeatmap, selectedFormation).
- 8 internal sub-components/helpers defined in-file: `formatDuration`,
  `getHeatmapTileStyle`, `getDensityZoneColor`, two `EditableField` variants
  (removed by FE-02), `formatSceneTime`, `ScenePlayer`,
  `FormationScenesView`, `OutputVideoTab`.
- Mixes data fetching, video polling, heatmap math, team-name editing, and a
  5-tab layout in one render tree.
- The stats fetch (~lines 559–565) has **no loading or error state** — errors
  are swallowed by `.catch(() => {})` and the user silently sees mock data.

## Affected Files

- packages/frontend/src/app/components/AnalysisResults.tsx
- packages/frontend/src/app/components/analysis/ (new directory)
- packages/frontend/src/app/lib/heatmap.ts (new)

## Proposed Approach

1. Mechanically lift the existing internal sub-components into
   `components/analysis/*.tsx` files with typed props interfaces — this is
   file movement plus prop typing, not a redesign. Suggested split (derive
   final names from the actual tab structure): `OutputVideoTab.tsx`,
   `FormationScenesView.tsx` (+ `ScenePlayer`), `HeatmapCard.tsx`,
   `PlayerStatsTable.tsx`, `ScoreTimeline.tsx`.
2. Extract the pure heatmap helpers (`getHeatmapTileStyle`,
   `getDensityZoneColor`, zone-center maps, court SVG constants
   `COURT_X/Y/W/H`, `LEFT_ZONE_CENTERS`, `RIGHT_ZONE_CENTERS`) into
   `lib/heatmap.ts`. Keep the rgba color values **as-is** — FE-06 converts
   them to theme tokens; don't do both moves at once.
3. `AnalysisResults.tsx` becomes a container: data loading via api.ts +
   `useMatchStatus`/`usePolling` (FE-03), tab layout, composition. Target
   under ~300 lines.
4. Add explicit loading / error / empty states for `fetchMatchStats` and
   `fetchFormationSummary` (which now throw `ApiError` per FE-01): skeleton
   or spinner while loading; an error card with a retry button on failure;
   distinguish 503 ("processing / database busy — retrying") from genuinely
   empty data. Use shadcn primitives from `components/ui/`.

## Out of Scope

- Color/token changes (FE-06).
- Behavioral changes to heatmap math, video playback, or tab content.
- Dashboard (FE-05).

## Acceptance Criteria

- [ ] `AnalysisResults.tsx` under ~300 lines.
- [ ] Every extracted component has a typed props interface; zero `any`.
- [ ] Stats fetch shows loading state and an error state with retry;
      503 messaging is distinct from "no data".
- [ ] `pnpm build` clean; all tabs render with unchanged appearance and
      behavior (manual smoke against a scored match).

## Verification

```bash
make lint && make typecheck && make build-frontend
```

## Notes

- FE-02 must land first (the in-file EditableField variants disappear there);
  FE-03 must land first (video/status polling moves into hooks).
- CLAUDE.md frontend conventions: compose with shadcn/ui primitives, `@/`
  import alias, Tailwind utilities for layout.

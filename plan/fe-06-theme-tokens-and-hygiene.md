# FE-06: Theme-token compliance + dead code / debug / dependency hygiene

| Field      | Value                              |
|------------|------------------------------------|
| Priority   | P3                                 |
| Effort     | S                                  |
| Package    | frontend                           |
| Depends on | FE-04, FE-05 (run last — avoids churn) |
| Blocks     | none                               |
| Status     | TODO                               |

## Problem

- Hard-coded colors violate the CLAUDE.md rule "Never hard-code colors — use
  the CSS variables in `src/styles/theme.css`":
  heatmap functions use literal `rgba(239, 68, 68, …)` /
  `rgba(37, 99, 235, …)` / `rgba(148, 163, 184, …)` and `#1e3a5f`
  (post-FE-04 these live in `lib/heatmap.ts`); court SVG markup uses literal
  hex (`#f8fafc`, `#64748b`, `#94a3b8`, `#cbd5e1`).
- Debug noise: 4 `console.log("DEBUG: …")` in `VideoUpload.tsx` (lines ~29,
  34, 41, 49) plus a stray log in the output-video path.
- Dead code: `components/figma/ImageWithFallback.tsx` (never imported),
  unused `selectedMatchId` state in `App.tsx` (~line 153), `getTeamColor` in
  Dashboard code (no callers — re-verify after FE-05 moved things).
- Unused dependencies in `package.json`: `@mui/material`, `@emotion/react`,
  `@emotion/styled`, `react-dnd`, `react-dnd-html5-backend`, `react-slick`,
  `react-responsive-masonry` — none imported anywhere in `src/`.

## Affected Files

- packages/frontend/src/app/lib/heatmap.ts
- packages/frontend/src/app/lib/themeColors.ts (new)
- packages/frontend/src/app/components/analysis/*.tsx (SVG colors)
- packages/frontend/src/app/components/VideoUpload.tsx
- packages/frontend/src/app/components/figma/ImageWithFallback.tsx (delete)
- packages/frontend/src/app/App.tsx
- packages/frontend/src/styles/theme.css
- packages/frontend/package.json

## Proposed Approach

1. Add semantic team/heatmap tokens to `theme.css` (e.g. `--color-team-a`,
   `--color-team-b`, `--color-unassigned`) mapped to the current values so
   nothing changes visually.
2. SVG/DOM colors: replace literals with `var(--…)` references.
3. JS-computed colors (rgba alpha ramps in heatmap math): create
   `lib/themeColors.ts` that reads tokens once via
   `getComputedStyle(document.documentElement).getPropertyValue(…)` and
   exposes `{ r, g, b }` triples; heatmap functions derive their alpha ramps
   from those.
4. Delete the DEBUG `console.log`s, `figma/ImageWithFallback.tsx` (and the
   `figma/` dir if then empty), unused `selectedMatchId`, and `getTeamColor`
   if still uncalled.
5. Remove the unused dependencies — but first re-verify each with
   `grep -rn "<pkg>" packages/frontend/src packages/frontend/*.ts packages/frontend/*.config.*`.
   **Keep `tailwind-merge`** (used by `components/ui/utils.ts` `cn()`) and
   **keep `react-router`** (CLAUDE.md explicitly anticipates introducing it).
6. `pnpm install` to update the lockfile, then full build.

## Out of Scope

- Any visual redesign — token values must match the current colors exactly.
- Touching `components/ui/` shadcn primitives.

## Acceptance Criteria

- [ ] `grep -rn "rgba(\|#[0-9a-fA-F]\{6\}" packages/frontend/src/app --include="*.tsx" --include="*.ts" | grep -v components/ui/`
      returns nothing except (optionally) documented fallbacks in
      `lib/themeColors.ts`.
- [ ] No `console.log` in app code (`src/app/`, excluding `console.warn`
      introduced by FE-03's SSE fallback).
- [ ] Dead files/symbols removed; `react-router` and `tailwind-merge` still
      present.
- [ ] `pnpm install && pnpm build` clean after dependency removal.

## Verification

```bash
make lint && make typecheck && make build-frontend
```

## Notes

- Run last (after FE-04/FE-05) so color extraction happens once in the final
  file locations instead of being redone after every component move.

# FE-07: Add ErrorBoundary

| Field      | Value    |
|------------|----------|
| Priority   | P2       |
| Effort     | S        |
| Package    | frontend |
| Depends on | none     |
| Blocks     | none     |
| Status     | TODO     |

## Problem

There is no React ErrorBoundary anywhere in the app. Any render-time error —
most likely inside the 1778-line `AnalysisResults` tree — blanks the entire
SPA to a white screen with no recovery path for the user.

## Affected Files

- packages/frontend/src/app/components/ErrorBoundary.tsx (new)
- packages/frontend/src/main.tsx
- packages/frontend/src/app/App.tsx

## Proposed Approach

1. Create one class-based `components/ErrorBoundary.tsx`
   (`componentDidCatch` + `getDerivedStateFromError`) with a fallback UI
   built from shadcn primitives (`Card`, `Button` from
   `@/app/components/ui/…`): short message, error name, and a reset button.
   Style with theme variables only — no hard-coded colors.
2. Accept props: `fallbackTitle?: string`, `onReset?: () => void`,
   `children`.
3. Wrap at two levels:
   - App root in `main.tsx` (last-resort catch).
   - Around the active view in `App.tsx` (keyed by the current view/state so
     the boundary resets on navigation), with `onReset` returning the user to
     the dashboard — a crash in AnalysisResults must not take Dashboard down.
4. Log caught errors with `console.error` (the only place that's
   appropriate).

## Out of Scope

- Error reporting/telemetry services.
- Per-widget granular boundaries — two levels are enough for the POC.

## Acceptance Criteria

- [ ] Temporarily throwing inside a view (e.g. `throw new Error('test')` in
      AnalysisResults render) shows the fallback card with a working
      "back to dashboard" reset instead of a white screen — remove the test
      throw afterwards.
- [ ] Dashboard remains reachable after a crash in another view.
- [ ] `pnpm build` clean.

## Verification

```bash
make lint && make typecheck && make build-frontend
```

## Notes

- Independent of all other tickets — can be merged any time (touches App.tsx
  only lightly; rebase trivially if FE-04/FE-05 are in flight).

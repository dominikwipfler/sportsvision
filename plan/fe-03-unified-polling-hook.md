# FE-03: One polling/subscription pattern via shared hooks

| Field      | Value    |
|------------|----------|
| Priority   | P2       |
| Effort     | M        |
| Package    | frontend |
| Depends on | FE-01    |
| Blocks     | FE-04, FE-05 |
| Status     | TODO     |

## Problem

Three divergent liveness patterns coexist:

- `App.tsx:164-200` — `setInterval(checkProcessingStatus, 10000)` polling.
- `AnalysisResults.tsx:441-480` — recursive `setTimeout(checkVideo, 5000)`
  polling for output-video readiness.
- `Dashboard.tsx:284-310` — `EventSource` on `/api/v1/status/stream` with
  `es.onerror = () => {}` — every SSE failure is silently ignored; if the
  backend goes down the connection churns forever with no fallback and no
  user feedback.

Cleanup logic, cancellation flags, and error handling are reimplemented (and
subtly different) in each.

## Affected Files

- packages/frontend/src/app/hooks/usePolling.ts (new)
- packages/frontend/src/app/hooks/useMatchStatus.ts (new)
- packages/frontend/src/app/App.tsx
- packages/frontend/src/app/components/AnalysisResults.tsx
- packages/frontend/src/app/components/Dashboard.tsx

## Proposed Approach

1. `hooks/usePolling.ts`:

   ```ts
   function usePolling<T>(
     fn: () => Promise<T>,
     intervalMs: number,
     opts?: { enabled?: boolean; stopWhen?: (v: T) => boolean },
   ): { data: T | null; error: ApiError | Error | null }
   ```

   Implemented with recursive `setTimeout` internally (no overlapping calls),
   guaranteed cleanup on unmount and on `enabled` flip, exposes the last
   error instead of swallowing it.
2. `useEventSourceWithFallback(url, onEvent)` (can live in the same file or
   its own): wires `onerror` to close the EventSource, `console.warn` once,
   and fall back to `usePolling` of the corresponding REST endpoint.
3. Extract the status-checking logic App and AnalysisResults share into one
   `useMatchStatus(matchId)` hook built on `usePolling` + the api.ts
   functions from FE-01.
4. Replace all three in-component implementations with the hooks. Keep
   current intervals (10 s status, 5 s video) as call-site arguments.

## Out of Scope

- Exponential backoff / retry budgets — POC doesn't need them; the hook's
  shape just shouldn't preclude them.
- Component splitting (FE-04/FE-05).

## Acceptance Criteria

- [ ] No raw `setInterval`/recursive-`setTimeout` polling loops and no
      `new EventSource` outside `src/app/hooks/`.
- [ ] SSE failure visibly degrades to polling (one `console.warn`, not
      silence; UI keeps updating).
- [ ] No orphan timers after unmount — verify via React StrictMode
      double-mount in dev (no duplicate requests after navigating away).
- [ ] `pnpm build` clean.

## Verification

```bash
make lint && make typecheck && make build-frontend
```

## Notes

- Depends on FE-01 because the hooks consume the unified api.ts functions and
  `ApiError`.

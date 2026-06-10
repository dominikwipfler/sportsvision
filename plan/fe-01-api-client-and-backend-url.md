# FE-01: Single backend-URL resolution and consistent API error contract

| Field      | Value               |
|------------|---------------------|
| Priority   | P1                  |
| Effort     | M                   |
| Package    | frontend            |
| Depends on | none                |
| Blocks     | FE-03, FE-04, FE-05 |
| Status     | TODO                |

## Problem

The backend URL is resolved in five places with three different strategies:

- `src/app/components/api.ts:63` — `import.meta.env.VITE_BACKEND_URL || ''`
- `src/app/components/VideoUpload.tsx:18`, `src/app/App.tsx:172`,
  `src/app/components/Dashboard.tsx:301` — `... || 'http://localhost:8000'`
- `src/app/components/AnalysisResults.tsx:294-296` —
  `window.location.origin.includes(':3000') ? origin.replace(':3000', ':8000') : 'http://localhost:8000'`
  (dev-time port-sniffing inside a component)

`api.ts` also mixes error contracts: some functions throw (`deleteMatch`),
others silently return `null` or `[]` on failure (`fetchGoals`,
`fetchLatestScore`, `fetchFormationSummary`) — callers must read each
implementation to know what failure looks like.

## Affected Files

- packages/frontend/src/app/lib/config.ts (new)
- packages/frontend/src/app/components/api.ts
- packages/frontend/src/app/App.tsx
- packages/frontend/src/app/components/VideoUpload.tsx
- packages/frontend/src/app/components/Dashboard.tsx
- packages/frontend/src/app/components/AnalysisResults.tsx

## Proposed Approach

1. Create `src/app/lib/config.ts`:

   ```ts
   export const BACKEND_URL = import.meta.env.VITE_BACKEND_URL ?? '';
   ```

   Empty string means same-origin (Vite proxy / production). Document in a
   comment that dev setups put `VITE_BACKEND_URL=http://localhost:8000` in
   `packages/frontend/.env.local` (per CLAUDE.md). Delete the port-sniffing
   block in AnalysisResults.
2. In `api.ts`, add a single low-level helper:

   ```ts
   export class ApiError extends Error { constructor(public status: number, message: string) {...} }
   async function apiFetch<T>(path: string, init?: RequestInit): Promise<T>
   ```

   It prefixes `BACKEND_URL`, throws `ApiError` on `!res.ok` (give 503 a
   distinct message — the backend will return it for "database unavailable"
   after BE-02), and parses JSON. Keep the existing in-flight dedup/cache
   logic — wire it around `apiFetch`, don't delete it.
3. Convert every exported `fetch*` function in `api.ts` to use `apiFetch`.
   The contract becomes uniform: **throw `ApiError` on failure, return data
   on success.** Update callers that relied on silent `null`/`[]` returns
   (today they just hide errors — a `.catch` that ignores is acceptable as a
   stopgap; FE-04/FE-05 add real error UI).
4. Replace every direct `fetch(\`${...}\`)` outside `api.ts` with api.ts
   functions. Where URLs are used as `<img src>`/`<video src>` (thumbnails,
   output video), add URL-builder helpers in `api.ts` (e.g.
   `thumbnailUrl(matchId)`, `outputVideoUrl(matchId)`) so string building
   also lives in one place. Add `uploadVideo(...)` for VideoUpload's POST.

## Out of Scope

- Polling/EventSource consolidation (FE-03).
- Loading/error UI states (FE-04/FE-05).
- Adopting ky/axios/react-query — explicitly excluded.

## Acceptance Criteria

- [ ] `grep -rn "VITE_BACKEND_URL\|localhost:8000" packages/frontend/src`
      matches only `lib/config.ts`.
- [ ] No `window.location.origin` port-sniffing anywhere.
- [ ] One documented error contract at the top of `api.ts`; every exported
      function follows it.
- [ ] No direct `fetch()` calls outside `api.ts`.
- [ ] `pnpm build` clean; app works against a running backend (upload, list,
      stats smoke).

## Verification

```bash
make lint && make typecheck && make build-frontend
```

## Notes

- Pairs with BE-02 (backend starts returning 503 for DB-unavailable); the
  distinct `ApiError` message for 503 is consumed by FE-04's error states.

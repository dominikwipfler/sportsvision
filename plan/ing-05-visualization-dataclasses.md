# ING-05: Replace dict[str, object] in visualization with types.py dataclasses

| Field      | Value                                |
|------------|--------------------------------------|
| Priority   | P3                                   |
| Effort     | M                                    |
| Package    | ingestion                            |
| Depends on | ING-02 (orchestrator passes the dicts) |
| Blocks     | none                                 |
| Status     | TODO                                 |

## Problem

The visualization modules pass untyped `dict[str, object]` payloads where the
package convention says "all data passed between stages uses the typed
dataclasses in `types.py`":

- `packages/ingestion/src/ingestion/visualization/annotator.py`
  (~lines 76–91) and `visualization/court_viz.py` (~lines 221–222) accept
  player/ball data as `dict[str, object]` accessed via `.get()` — a typo'd
  key means silently missing data, not an error, and there is no IDE support.
- This forces a cluster of `# type: ignore` comments (the package has ~38
  total, mostly `np.ndarray` type-arg suppressions).

## Affected Files

- packages/ingestion/src/ingestion/visualization/annotator.py
- packages/ingestion/src/ingestion/visualization/court_viz.py
- packages/ingestion/src/ingestion/types.py
- packages/ingestion/src/ingestion/orchestrator.py (call sites)

## Proposed Approach

1. Inspect what keys the dicts actually carry. Reuse the existing dataclasses
   in `types.py` (`FrameState`, `BoundingBox`, …) where they fit; add small
   frozen dataclasses (e.g. `CourtPlayer`, `CourtBall`) to `types.py` only if
   a needed shape is genuinely missing.
2. Change `annotator.py` / `court_viz.py` signatures to accept the
   dataclasses; update the orchestrator call sites that build the dicts to
   construct dataclasses instead.
3. While editing these files, remove `# type: ignore` comments that the
   change makes unnecessary; for trivial numpy cases switch to
   `numpy.typing.NDArray[np.uint8]`-style annotations. Do **not** attempt a
   repo-wide type-ignore purge — only the files this ticket touches.

## Out of Scope

- Visual output changes of any kind.
- Type-ignore cleanup outside the touched files.

## Acceptance Criteria

- [ ] No `dict[str, object]` parameters remain in `visualization/`.
- [ ] `# type: ignore` count in touched files is zero, or each remaining one
      carries a specific rule code and short justification.
- [ ] `ty` passes (all rules are errors per repo config).
- [ ] Rendered annotation output unchanged for the same inputs.

## Verification

```bash
make lint && make typecheck
cd packages/ingestion && uv run pytest -m "not integration"
```

## Notes

- Depends on ING-02 because the orchestrator (which builds these payloads) is
  restructured there — do this after to avoid merge conflicts.

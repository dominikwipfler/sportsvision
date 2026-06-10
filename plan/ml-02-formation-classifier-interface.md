# ML-02: FormationClassifier protocol + batch position loading in _classify_formations

| Field      | Value  |
|------------|--------|
| Priority   | P1     |
| Effort     | L      |
| Package    | ml     |
| Depends on | ML-01  |
| Blocks     | ML-03  |
| Status     | TODO   |

## Problem

`_classify_formations` in `packages/ml/src/ml/scoring.py` (~lines 203–344):

- Executes one SQL query **per frame per team** (~lines 285–304) —
  O(frames × teams) round trips per match. With thousands of frames this
  dominates scoring time.
- Conditionally branches between two formation classifiers — rule-based
  (`analysis/formation.py`) and contrastive
  (`analysis/formation_contrastive.py`) — inside the loop, with duplicated
  position-loading logic and an `assert isinstance` + local import
  (~lines 306–315). Adding a third strategy means more branching.
- Batches are typed `list[tuple]` with `# type: ignore[type-arg]`
  (~lines 158, 189, 270) — callers can't see the row structure.

## Affected Files

- packages/ml/src/ml/scoring.py
- packages/ml/src/ml/analysis/formation.py
- packages/ml/src/ml/analysis/formation_contrastive.py
- packages/ml/src/ml/analysis/base.py (new) or analysis/__init__.py
- packages/ml/src/ml/data/features.py
- packages/ml/tests/ (golden test)

## Proposed Approach

1. Define a protocol in `analysis/base.py`:

   ```python
   class FormationClassifier(Protocol):
       def classify(
           self, positions: list[tuple[float, float]],
           *, defending_left: bool, use_court: bool,
       ) -> str: ...
   ```

   Add a thin `RuleBasedFormationClassifier` wrapping
   `formation.classify(...)`, and adapt `ContrastiveFormationClassifier` to
   conform (it may ignore `defending_left`). Keep embedding output as a
   contrastive-specific optional capability (e.g. an `embed_or_none(...)`
   method checked via `hasattr`/separate protocol — do not force it into the
   shared interface).
2. Replace the per-frame queries with **one** query in `data/features.py`:
   `load_team_positions(conn, match_id, stride) -> dict[tuple[int, str], list[tuple[float, float]]]`
   selecting all on-court player positions (court coords with pixel
   fallback, matching current per-frame query semantics), grouped in Python.
   Fold the existing `frame_team_avg_x` pre-load (~lines 239–253) into the
   same pass.
3. Rewrite `_classify_formations` as: load once → loop in memory with a
   single dispatch point on the protocol → batch insert (keep the existing
   1000-row insert batching).
4. Type the row batches: introduce `FormationRow` (NamedTuple) and use
   `list[FormationRow]`; remove the associated `# type: ignore[type-arg]`
   comments.
5. Add a golden test: build a small fixture DuckDB (a few frames, two teams,
   known positions), run `_classify_formations` with the rule-based
   classifier, and assert the exact `formations` rows. Run it before and
   after the refactor to prove identical output.

## Out of Scope

- Scene aggregation (ML-03 — same file, next ticket).
- Changing classification thresholds or algorithm behavior.
- Training code.

## Acceptance Criteria

- [ ] Zero SQL executed inside the frame loop.
- [ ] One dispatch point on `FormationClassifier`; no `isinstance` branching
      in the loop body.
- [ ] Identical `formations` / `formation_embeddings` rows for the fixture
      match (golden test green before and after).
- [ ] `list[tuple]` + `type: ignore[type-arg]` replaced by `FormationRow` in
      the touched code paths.

## Verification

```bash
make lint && make typecheck
cd packages/ml && uv run pytest -m "not integration"
```

## Notes

- CLAUDE.md: `analysis/` modules are pure functions (no DB, no GPU) — the
  protocol + wrappers must stay pure; all loading stays in `data/features.py`
  and `scoring.py`.
- `MatchScorer` remains the only DuckDB **writer** in the ml package.

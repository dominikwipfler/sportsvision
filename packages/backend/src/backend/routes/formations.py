"""
Formation analysis endpoints.

GET /api/v1/matches/{match_id}/formations
    Returns per-frame formation labels for both teams (rule-based or contrastive).

GET /api/v1/matches/{match_id}/formation-summary
    Returns formation frequency distribution for the match.
"""

from __future__ import annotations

import logging
from collections import Counter

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.db import query_duckdb

logger = logging.getLogger(__name__)
router = APIRouter()


class FormationFrame(BaseModel):
    frame_id: int
    team: str
    formation: str
    source: str  # "contrastive" | "rule-based" | "unknown"


class FormationSummary(BaseModel):
    team: str
    formations: dict[str, int]  # formation label → frame count
    dominant: str  # most frequent formation


@router.get("/matches/{match_id}/formations", response_model=list[FormationFrame])
async def get_formations(match_id: str) -> list[FormationFrame]:
    """
    Return formation labels per frame per team.

    Prefers contrastive embeddings (formation_embeddings table) when available;
    falls back to rule-based labels from the formations table.
    """
    # Try contrastive table first
    rows = query_duckdb(
        """
        SELECT frame_id, team, formation, 'contrastive' AS source
        FROM formation_embeddings
        WHERE match_id = ?
        ORDER BY frame_id, team
        """,
        [match_id],
    )

    if not rows:
        # Fall back to rule-based
        rows = query_duckdb(
            """
            SELECT frame_id, team, formation, 'rule-based' AS source
            FROM formations
            WHERE match_id = ?
            ORDER BY frame_id, team
            """,
            [match_id],
        )

    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"No formation data for match '{match_id}'. Run wels-score first.",
        )

    return [
        FormationFrame(
            frame_id=int(r["frame_id"]),
            team=str(r["team"]),
            formation=str(r["formation"]),
            source=str(r["source"]),
        )
        for r in rows
    ]


@router.get("/matches/{match_id}/formation-summary", response_model=list[FormationSummary])
async def get_formation_summary(match_id: str) -> list[FormationSummary]:
    """Return formation frequency distribution per team for the match."""
    frames = await get_formations(match_id)

    by_team: dict[str, list[str]] = {}
    for f in frames:
        by_team.setdefault(f.team, []).append(f.formation)

    summaries = []
    for team, labels in sorted(by_team.items()):
        counts = dict(Counter(labels))
        dominant = max(counts, key=lambda k: counts[k])
        summaries.append(FormationSummary(team=team, formations=counts, dominant=dominant))

    return summaries

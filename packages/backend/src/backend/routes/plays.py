"""
Play detection endpoints (Spielzugerkennung).

GET /api/v1/matches/{match_id}/plays
    Returns detected play events with timestamps, confidence and trajectory
    details for the field visualisation. Filterable by play_type and team.

GET /api/v1/matches/{match_id}/play-summary
    Returns event counts per play type and team.

Data is written by wels-score (step 4) or standalone wels-plays into the
play_events table.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from backend.db import query_duckdb

logger = logging.getLogger(__name__)
router = APIRouter()


class PlayEvent(BaseModel):
    event_id: int
    play_type: str  # "kreuzen" | "einlaeufer" | "parallelstoss" | "tempogegenstoss"
    team: str  # attacking team: "A" | "B"
    start_frame: int
    end_frame: int
    start_time_s: float
    end_time_s: float
    confidence: float  # heuristic 0..1
    track_ids: list[int]
    details: dict[str, Any] | None  # detector metadata + trajectories for the UI


class PlaySummary(BaseModel):
    play_type: str
    team: str
    count: int
    avg_confidence: float


@router.get("/matches/{match_id}/plays", response_model=list[PlayEvent])
async def get_plays(
    match_id: str,
    play_type: str | None = Query(default=None),
    team: str | None = Query(default=None),
) -> list[PlayEvent]:
    """
    Return detected play events for a match, ordered by start time.

    Optional query params:
      ?play_type=kreuzen   — filter to one play type
      ?team=A              — filter to one attacking team

    Returns an empty list when no plays were detected (or scoring has not run),
    so the frontend can show its empty state without a 404 special case.
    """
    filters = ["match_id = ?"]
    params: list[object] = [match_id]

    if play_type is not None:
        filters.append("play_type = ?")
        params.append(play_type)
    if team is not None:
        filters.append("team = ?")
        params.append(team)

    where = " AND ".join(filters)
    rows = query_duckdb(
        f"""
        SELECT event_id, play_type, team, start_frame, end_frame,
               start_time_s, end_time_s, confidence, track_ids, details
        FROM play_events
        WHERE {where}
        ORDER BY start_time_s
        """,
        params,
    )

    return [
        PlayEvent(
            event_id=int(r["event_id"]),
            play_type=str(r["play_type"]),
            team=str(r["team"]),
            start_frame=int(r["start_frame"]),
            end_frame=int(r["end_frame"]),
            start_time_s=float(r["start_time_s"]),
            end_time_s=float(r["end_time_s"]),
            confidence=float(r["confidence"]),
            track_ids=_parse_json(r["track_ids"], default=[]),
            details=_parse_json(r["details"], default=None),
        )
        for r in rows
    ]


@router.get("/matches/{match_id}/play-summary", response_model=list[PlaySummary])
async def get_play_summary(match_id: str) -> list[PlaySummary]:
    """Return play frequency per type and team for the match."""
    rows = query_duckdb(
        """
        SELECT play_type, team, COUNT(*) AS count, AVG(confidence) AS avg_confidence
        FROM play_events
        WHERE match_id = ?
        GROUP BY play_type, team
        ORDER BY play_type, team
        """,
        [match_id],
    )

    return [
        PlaySummary(
            play_type=str(r["play_type"]),
            team=str(r["team"]),
            count=int(r["count"]),
            avg_confidence=round(float(r["avg_confidence"]), 3),
        )
        for r in rows
    ]


def _parse_json(value: object, default: Any) -> Any:
    """Tolerant JSON column parser — detection output is trusted but optional."""
    if value is None:
        return default
    try:
        return json.loads(str(value))
    except (json.JSONDecodeError, TypeError):
        return default

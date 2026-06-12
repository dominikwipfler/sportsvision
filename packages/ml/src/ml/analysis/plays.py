"""
Rule-based play detection (Spielzugerkennung) on top-view court coordinates.

Detects offensive plays from the homography-mapped player positions in DuckDB
(players.court_x / court_y, court 40m x 20m, goals at x=0 and x=40):

  "kreuzen"          two attackers swap lateral positions in front of the
                     defence (crossing / Kreuzen)
  "einlaeufer"       a backcourt attacker runs in towards the 6m circle
                     (Einläufer / Kreisläufer-Einlauf)
  "tempogegenstoss"  the whole team moves quickly from its own half into the
                     opponent half (fast break)

Everything in this module is a pure function — no DB, no GPU. SQL reads and
play_events writes live in ml.scoring (single DB-writer convention).

Why rule-based and not DTW: track IDs are not stable player identities (tracks
break after seconds), team labels flicker, and no labelled reference plays
exist to build templates from. Geometric predicates over short sliding windows
work on track *fragments* and need no training data. See DESIGN.md next to
this file for the full reasoning and threshold derivation.

Input row format (one row per player per frame, court-mapped only):
    {"frame_id": int, "timestamp_s": float, "track_id": int,
     "team": "A"|"B"|"unknown", "x": float, "y": float}

All thresholds are *time-based* (seconds, metres, m/s) so detection behaves
identically at 30 fps and at strided ingestion rates (e.g. every 2nd frame).
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

# ---------------------------------------------------------------------------
# Court geometry (must match ingestion.pipeline.court_reference)
# ---------------------------------------------------------------------------

COURT_LENGTH = 40.0  # metres, goals at x=0 and x=40
COURT_WIDTH = 20.0  # metres, sidelines at y=0 and y=20

# ---------------------------------------------------------------------------
# Preprocessing thresholds
# ---------------------------------------------------------------------------

_MAX_GAP_S = 1.0  # split a track into segments at detection gaps longer than this
_MIN_SEGMENT_S = 1.0  # discard segments shorter than this
_MIN_SEGMENT_POINTS = 5
_SMOOTH_WINDOW = 5  # centred moving-average window (samples) for x/y smoothing

# ---------------------------------------------------------------------------
# Attack-context thresholds
# ---------------------------------------------------------------------------

_CONTEXT_BIN_S = 1.0  # time resolution of attack-context inference
_CONTEXT_MIN_POINTS = 3  # min positions per team per bin
# A positional attack clusters all players near one goal. If the median x of
# all players sits between these bounds the situation is transition/unclear.
_CONTEXT_GOAL_NEAR_X = 14.0
# The attacking team stands *further* from the goal than the compact defence;
# require at least this margin (metres) between the team means.
_CONTEXT_MIN_MARGIN = 1.0

# ---------------------------------------------------------------------------
# Kreuzen (crossing) thresholds
# ---------------------------------------------------------------------------

_CROSS_MIN_OVERLAP_S = 0.8  # two tracks must coexist at least this long
_CROSS_MIN_SPEED = 1.2  # m/s — both players must actually be running
_CROSS_MAX_DIST = 2.5  # m — max distance between players at the swap moment
_CROSS_ZONE_MIN = 4.5  # m — distance band to the attacked goal where
_CROSS_ZONE_MAX = 16.0  # backcourt crossings happen (outside circle, inside 9m+)
_CROSS_WINDOW_S = 1.5  # event window: crossing time +/- this
_CROSS_MIN_DEFENDERS = 2  # local fallback: defenders between crossers and goal

# ---------------------------------------------------------------------------
# Einläufer (run-in towards the circle) thresholds
# ---------------------------------------------------------------------------

_RUNIN_START_DIST = 9.5  # m — run starts in the backcourt (outside 9m)
_RUNIN_END_DIST = 7.5  # m — and ends near the circle
_RUNIN_MIN_APPROACH = 3.0  # m — net distance gained towards the goal
_RUNIN_MAX_RUN_S = 5.0  # s — approach must happen within this window
_RUNIN_MONOTONIC_FRAC = 0.7  # fraction of samples that must move goal-wards
_RUNIN_HOLD_S = 1.0  # s — player stays near the circle afterwards
_RUNIN_HOLD_DIST = 8.5  # m — "near the circle" for the hold check
_RUNIN_MAX_START_DIST = 16.0  # m — run starts inside the attack space (not a counter)

# ---------------------------------------------------------------------------
# Tempogegenstoß (fast break) thresholds
# ---------------------------------------------------------------------------

_BREAK_MIN_PLAYERS = 3  # centroid needs at least this many court-mapped players
_BREAK_MIN_SPEED = 2.0  # m/s — sustained centroid speed towards the goal
# Faster than a human sprint = centroid jump caused by tracks entering/leaving
# the camera view, not actual movement.
_BREAK_MAX_SPEED = 7.0
_BREAK_MIN_DISPLACEMENT = 12.0  # m — net centroid movement
_BREAK_MAX_DURATION_S = 10.0  # s — the displacement must happen within this
_BREAK_DIP_TOLERANCE_S = 0.6  # s — brief speed dips that do not end the run
_BREAK_START_OWN_HALF_X = 20.0  # centroid starts in its own half
_BREAK_CROSS_MARGIN = 2.0  # m — centroid ends clearly inside the opponent half
_BREAK_CONTEXT_LOOKAHEAD_S = 4.0  # s — window after the run to find the attack context

# ---------------------------------------------------------------------------
# Event post-processing
# ---------------------------------------------------------------------------

_MERGE_GAP_S = 1.0  # merge same-type same-team events closer than this
_TRAJECTORY_MAX_POINTS = 25  # downsampled points stored per track for the UI


@dataclass
class TrackSegment:
    """A gap-free, smoothed run of one track_id with derived velocities."""

    track_id: int
    team: str  # majority vote over the segment: 'A' | 'B' | 'unknown'
    frame_ids: list[int]
    times: list[float]
    xs: list[float]
    ys: list[float]
    vxs: list[float]  # m/s, central differences on the smoothed positions
    vys: list[float]

    def index_of_frame(self, frame_id: int) -> int | None:
        i = bisect.bisect_left(self.frame_ids, frame_id)
        if i < len(self.frame_ids) and self.frame_ids[i] == frame_id:
            return i
        return None

    @property
    def start_s(self) -> float:
        return self.times[0]

    @property
    def end_s(self) -> float:
        return self.times[-1]


@dataclass
class AttackContext:
    """One time bin of inferred attack direction during a positional attack."""

    start_s: float
    end_s: float
    goal_x: float  # the attacked goal: 0.0 or 40.0
    attacking_team: str  # 'A' | 'B'


@dataclass
class PlayEvent:
    """A detected play with timestamps, involved tracks and UI metadata."""

    play_type: str  # 'kreuzen' | 'einlaeufer' | 'tempogegenstoss'
    team: str  # attacking team: 'A' | 'B'
    start_frame: int
    end_frame: int
    start_time_s: float
    end_time_s: float
    confidence: float  # heuristic 0..1
    track_ids: list[int]
    details: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Preprocessing
# ---------------------------------------------------------------------------


def _moving_average(values: list[float], window: int) -> list[float]:
    """Centred moving average; edges use a shrunken window."""
    if window <= 1 or len(values) <= 2:
        return list(values)
    half = window // 2
    out: list[float] = []
    for i in range(len(values)):
        lo = max(0, i - half)
        hi = min(len(values), i + half + 1)
        out.append(sum(values[lo:hi]) / (hi - lo))
    return out


def build_segments(
    rows: list[dict[str, Any]],
    max_gap_s: float = _MAX_GAP_S,
    min_duration_s: float = _MIN_SEGMENT_S,
    min_points: int = _MIN_SEGMENT_POINTS,
    smooth_window: int = _SMOOTH_WINDOW,
) -> list[TrackSegment]:
    """
    Convert raw per-frame player rows into smoothed track segments.

    Tracks are split at detection gaps > max_gap_s (YOLO/ByteTrack tracks break
    often; a re-used track_id after a long gap is usually a different player).
    The per-frame team label flickers, so each segment gets the majority label.
    Velocities are derived from the smoothed positions because the velocity
    columns in DuckDB are unpopulated.
    """
    by_track: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        by_track.setdefault(int(row["track_id"]), []).append(row)

    segments: list[TrackSegment] = []
    for track_id, track_rows in by_track.items():
        track_rows.sort(key=lambda r: r["frame_id"])

        # Split at time gaps
        chunks: list[list[dict[str, Any]]] = [[track_rows[0]]]
        for prev, cur in pairwise(track_rows):
            if cur["timestamp_s"] - prev["timestamp_s"] > max_gap_s:
                chunks.append([])
            chunks[-1].append(cur)

        for chunk in chunks:
            if len(chunk) < min_points:
                continue
            duration = chunk[-1]["timestamp_s"] - chunk[0]["timestamp_s"]
            if duration < min_duration_s:
                continue

            times = [float(r["timestamp_s"]) for r in chunk]
            xs = _moving_average([float(r["x"]) for r in chunk], smooth_window)
            ys = _moving_average([float(r["y"]) for r in chunk], smooth_window)

            # Central-difference velocities
            n = len(times)
            vxs = [0.0] * n
            vys = [0.0] * n
            for i in range(n):
                lo = max(0, i - 1)
                hi = min(n - 1, i + 1)
                dt = times[hi] - times[lo]
                if dt > 0:
                    vxs[i] = (xs[hi] - xs[lo]) / dt
                    vys[i] = (ys[hi] - ys[lo]) / dt

            # Majority team label (robust against per-frame flicker)
            counts: dict[str, int] = {}
            for r in chunk:
                counts[str(r["team"])] = counts.get(str(r["team"]), 0) + 1
            team = max(counts, key=lambda k: counts[k])

            segments.append(
                TrackSegment(
                    track_id=track_id,
                    team=team,
                    frame_ids=[int(r["frame_id"]) for r in chunk],
                    times=times,
                    xs=xs,
                    ys=ys,
                    vxs=vxs,
                    vys=vys,
                )
            )

    segments.sort(key=lambda s: s.start_s)
    return segments


def infer_attack_contexts(
    rows: list[dict[str, Any]],
    bin_s: float = _CONTEXT_BIN_S,
) -> list[AttackContext]:
    """
    Infer, per time bin, which goal is being attacked and by which team.

    Heuristic for positional attacks (works without has_ball, which is missing
    for most matches): both teams cluster near one goal; the defending team
    stands compactly at the circle, so the team with the *larger* mean distance
    to that goal is attacking.
    """
    if not rows:
        return []

    t_max = max(float(r["timestamp_s"]) for r in rows)
    n_bins = int(t_max / bin_s) + 1
    bins: list[dict[str, list[float]]] = [{"all": [], "A": [], "B": []} for _ in range(n_bins)]
    for r in rows:
        b = bins[int(float(r["timestamp_s"]) / bin_s)]
        x = float(r["x"])
        b["all"].append(x)
        team = str(r["team"])
        if team in ("A", "B"):
            b[team].append(x)

    contexts: list[AttackContext] = []
    for i, b in enumerate(bins):
        if len(b["A"]) < _CONTEXT_MIN_POINTS or len(b["B"]) < _CONTEXT_MIN_POINTS:
            continue
        xs_all = sorted(b["all"])
        median_x = xs_all[len(xs_all) // 2]

        if median_x < _CONTEXT_GOAL_NEAR_X:
            goal_x = 0.0
        elif median_x > COURT_LENGTH - _CONTEXT_GOAL_NEAR_X:
            goal_x = COURT_LENGTH
        else:
            continue  # transition / unclear

        mean_dist_a = sum(abs(x - goal_x) for x in b["A"]) / len(b["A"])
        mean_dist_b = sum(abs(x - goal_x) for x in b["B"]) / len(b["B"])
        if abs(mean_dist_a - mean_dist_b) < _CONTEXT_MIN_MARGIN:
            continue  # no clear attacker/defender separation

        contexts.append(
            AttackContext(
                start_s=i * bin_s,
                end_s=(i + 1) * bin_s,
                goal_x=goal_x,
                attacking_team="A" if mean_dist_a > mean_dist_b else "B",
            )
        )
    return contexts


def context_at(contexts: list[AttackContext], t: float) -> AttackContext | None:
    """Return the attack context covering time t, or None."""
    for ctx in contexts:
        if ctx.start_s <= t < ctx.end_s:
            return ctx
    return None


def _frame_positions(
    rows: list[dict[str, Any]],
) -> dict[int, dict[str, list[tuple[float, float]]]]:
    """Index raw rows as frame_id → team → [(x, y), ...] for defender lookups."""
    index: dict[int, dict[str, list[tuple[float, float]]]] = {}
    for r in rows:
        team = str(r["team"])
        if team not in ("A", "B"):
            continue
        index.setdefault(int(r["frame_id"]), {}).setdefault(team, []).append(
            (float(r["x"]), float(r["y"]))
        )
    return index


def _trajectory(
    seg: TrackSegment, t0: float, t1: float, max_points: int = _TRAJECTORY_MAX_POINTS
) -> list[list[float]]:
    """Downsampled [t, x, y] polyline of a segment within [t0, t1] (for the UI)."""
    pts = [
        [round(t, 2), round(x, 2), round(y, 2)]
        for t, x, y in zip(seg.times, seg.xs, seg.ys, strict=True)
        if t0 <= t <= t1
    ]
    if len(pts) <= max_points:
        return pts
    stride = (len(pts) - 1) / (max_points - 1)
    return [pts[round(i * stride)] for i in range(max_points)]


def _dist(x1: float, y1: float, x2: float, y2: float) -> float:
    return ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5


def _goal_dist(x: float, y: float, goal_x: float) -> float:
    """Distance to the goal centre (goals sit at mid-width)."""
    return _dist(x, y, goal_x, COURT_WIDTH / 2)


# ---------------------------------------------------------------------------
# Detector 1 — Kreuzen (crossing)
# ---------------------------------------------------------------------------


def detect_kreuzen(
    segments: list[TrackSegment],
    contexts: list[AttackContext],
    frame_positions: dict[int, dict[str, list[tuple[float, float]]]],
) -> list[PlayEvent]:
    """
    Two same-team attackers swap their lateral (y) order in front of the goal.

    Required at the swap moment: both players run (>= _CROSS_MIN_SPEED) with
    opposite lateral directions, pass within _CROSS_MAX_DIST of each other, and
    are inside the backcourt attack band of the attacked goal. The attacked
    goal comes from the attack context; without context a local fallback
    requires defenders between the crossers and the nearest goal.
    """
    events: list[PlayEvent] = []
    by_team: dict[str, list[TrackSegment]] = {}
    for seg in segments:
        if seg.team in ("A", "B"):
            by_team.setdefault(seg.team, []).append(seg)

    for team, team_segments in by_team.items():
        for a_idx in range(len(team_segments)):
            seg_a = team_segments[a_idx]
            for seg_b in team_segments[a_idx + 1 :]:
                if seg_a.track_id == seg_b.track_id:
                    continue
                # Quick temporal overlap rejection
                if (
                    min(seg_a.end_s, seg_b.end_s) - max(seg_a.start_s, seg_b.start_s)
                    < _CROSS_MIN_OVERLAP_S
                ):
                    continue

                common = sorted(set(seg_a.frame_ids) & set(seg_b.frame_ids))
                if len(common) < 2:
                    continue

                event = _find_crossing(seg_a, seg_b, common, contexts, frame_positions, team)
                if event is not None:
                    events.append(event)

    return events


def _find_crossing(
    seg_a: TrackSegment,
    seg_b: TrackSegment,
    common_frames: list[int],
    contexts: list[AttackContext],
    frame_positions: dict[int, dict[str, list[tuple[float, float]]]],
    team: str,
) -> PlayEvent | None:
    """Scan the shared frames of two segments for a valid lateral swap."""
    prev_dy: float | None = None
    prev_t: float | None = None

    for frame_id in common_frames:
        i = seg_a.index_of_frame(frame_id)
        j = seg_b.index_of_frame(frame_id)
        assert i is not None and j is not None
        dy = seg_a.ys[i] - seg_b.ys[j]

        if prev_dy is not None and prev_t is not None and prev_dy * dy < 0:
            # Lateral order swapped between the previous and current sample
            t_cross = (seg_a.times[i] + prev_t) / 2

            speed_a = (seg_a.vxs[i] ** 2 + seg_a.vys[i] ** 2) ** 0.5
            speed_b = (seg_b.vxs[j] ** 2 + seg_b.vys[j] ** 2) ** 0.5
            opposite_lateral = seg_a.vys[i] * seg_b.vys[j] < 0
            pair_dist = _dist(seg_a.xs[i], seg_a.ys[i], seg_b.xs[j], seg_b.ys[j])

            if (
                min(speed_a, speed_b) >= _CROSS_MIN_SPEED
                and opposite_lateral
                and pair_dist <= _CROSS_MAX_DIST
            ):
                goal_x = _crossing_goal(
                    seg_a, seg_b, i, j, t_cross, frame_id, contexts, frame_positions, team
                )
                if goal_x is not None:
                    t0 = max(t_cross - _CROSS_WINDOW_S, min(seg_a.start_s, seg_b.start_s))
                    t1 = min(t_cross + _CROSS_WINDOW_S, max(seg_a.end_s, seg_b.end_s))
                    confidence = min(
                        0.95,
                        0.5
                        + 0.2 * min(1.0, min(speed_a, speed_b) / 3.0)
                        + 0.25 * (1.0 - pair_dist / _CROSS_MAX_DIST),
                    )
                    frames_in = [f for f in common_frames if _frame_time(seg_a, f, t0, t1)]
                    return PlayEvent(
                        play_type="kreuzen",
                        team=team,
                        start_frame=frames_in[0] if frames_in else frame_id,
                        end_frame=frames_in[-1] if frames_in else frame_id,
                        start_time_s=round(t0, 3),
                        end_time_s=round(t1, 3),
                        confidence=round(confidence, 3),
                        track_ids=[seg_a.track_id, seg_b.track_id],
                        details={
                            "goal_x": goal_x,
                            "cross_time_s": round(t_cross, 2),
                            "pair_distance_m": round(pair_dist, 2),
                            "tracks": [
                                {"track_id": seg_a.track_id, "points": _trajectory(seg_a, t0, t1)},
                                {"track_id": seg_b.track_id, "points": _trajectory(seg_b, t0, t1)},
                            ],
                        },
                    )

        prev_dy = dy
        prev_t = seg_a.times[i]

    return None


def _frame_time(seg: TrackSegment, frame_id: int, t0: float, t1: float) -> bool:
    idx = seg.index_of_frame(frame_id)
    return idx is not None and t0 <= seg.times[idx] <= t1


def _crossing_goal(
    seg_a: TrackSegment,
    seg_b: TrackSegment,
    i: int,
    j: int,
    t_cross: float,
    frame_id: int,
    contexts: list[AttackContext],
    frame_positions: dict[int, dict[str, list[tuple[float, float]]]],
    team: str,
) -> float | None:
    """
    Validate the attack zone and return the attacked goal x, or None.

    Preferred source is the inferred attack context. Without one (sparse data),
    fall back to the nearest goal and require a defensive screen: at least
    _CROSS_MIN_DEFENDERS opponents closer to that goal than the crossers.
    """
    ctx = context_at(contexts, t_cross)
    if ctx is not None:
        if ctx.attacking_team != team:
            return None
        goal_x = ctx.goal_x
    else:
        mid_x = (seg_a.xs[i] + seg_b.xs[j]) / 2
        goal_x = 0.0 if mid_x < COURT_LENGTH / 2 else COURT_LENGTH

    dist_a = _goal_dist(seg_a.xs[i], seg_a.ys[i], goal_x)
    dist_b = _goal_dist(seg_b.xs[j], seg_b.ys[j], goal_x)
    if not (
        _CROSS_ZONE_MIN <= dist_a <= _CROSS_ZONE_MAX
        and _CROSS_ZONE_MIN <= dist_b <= _CROSS_ZONE_MAX
    ):
        return None

    if ctx is None:
        opponent = "B" if team == "A" else "A"
        opponents = frame_positions.get(frame_id, {}).get(opponent, [])
        screen = sum(1 for x, y in opponents if _goal_dist(x, y, goal_x) < min(dist_a, dist_b))
        if screen < _CROSS_MIN_DEFENDERS:
            return None

    return goal_x


# ---------------------------------------------------------------------------
# Detector 2 — Einläufer (run-in towards the circle)
# ---------------------------------------------------------------------------


def detect_einlaeufer(
    segments: list[TrackSegment],
    contexts: list[AttackContext],
) -> list[PlayEvent]:
    """
    An attacker leaves the backcourt and runs in towards the 6m circle.

    Pattern on a single segment: distance to the attacked goal drops from
    > _RUNIN_START_DIST to < _RUNIN_END_DIST within _RUNIN_MAX_RUN_S, mostly
    monotonically, and the player then stays near the circle (hold check).
    Requires an attack context so a fast-break sprint is not mislabelled.
    """
    events: list[PlayEvent] = []

    for seg in segments:
        if seg.team not in ("A", "B"):
            continue

        i = 0
        n = len(seg.times)
        while i < n:
            ctx = context_at(contexts, seg.times[i])
            if ctx is None or ctx.attacking_team != seg.team:
                i += 1
                continue

            d_i = _goal_dist(seg.xs[i], seg.ys[i], ctx.goal_x)
            if not (_RUNIN_START_DIST < d_i <= _RUNIN_MAX_START_DIST):
                i += 1
                continue

            event_end = _find_runin(seg, i, ctx.goal_x)
            if event_end is None:
                i += 1
                continue

            j, hold_end_idx = event_end
            d_j = _goal_dist(seg.xs[j], seg.ys[j], ctx.goal_x)
            confidence = min(
                0.95,
                0.5
                + 0.2 * min(1.0, (d_i - d_j) / 6.0)
                + 0.2 * min(1.0, (_RUNIN_END_DIST - d_j) / 3.0),
            )
            t0, t1 = seg.times[i], seg.times[hold_end_idx]
            events.append(
                PlayEvent(
                    play_type="einlaeufer",
                    team=seg.team,
                    start_frame=seg.frame_ids[i],
                    end_frame=seg.frame_ids[hold_end_idx],
                    start_time_s=round(t0, 3),
                    end_time_s=round(t1, 3),
                    confidence=round(max(0.3, confidence), 3),
                    track_ids=[seg.track_id],
                    details={
                        "goal_x": ctx.goal_x,
                        "start_dist_m": round(d_i, 2),
                        "end_dist_m": round(d_j, 2),
                        "tracks": [{"track_id": seg.track_id, "points": _trajectory(seg, t0, t1)}],
                    },
                )
            )
            i = hold_end_idx + 1  # continue after this event, no overlaps per segment

    return events


def _find_runin(seg: TrackSegment, i: int, goal_x: float) -> tuple[int, int] | None:
    """
    Find a valid run-in starting at index i. Returns (arrival_idx, hold_end_idx).
    """
    n = len(seg.times)
    dists = [_goal_dist(seg.xs[k], seg.ys[k], goal_x) for k in range(i, n)]

    for off in range(1, len(dists)):
        j = i + off
        if seg.times[j] - seg.times[i] > _RUNIN_MAX_RUN_S:
            break
        if dists[off] >= _RUNIN_END_DIST:
            continue
        if dists[0] - dists[off] < _RUNIN_MIN_APPROACH:
            continue

        # Mostly monotonic approach
        decreasing = sum(1 for k in range(off) if dists[k + 1] <= dists[k] + 0.15)
        if decreasing / off < _RUNIN_MONOTONIC_FRAC:
            continue

        # Anchor the hold check at the *deepest* point of the run, not the first
        # sample below the threshold — otherwise a feint (run in, turn straight
        # back out) still has enough shallow samples to pass.
        deepest = j
        deepest_dist = dists[off]
        for k in range(j + 1, n):
            if seg.times[k] - seg.times[j] > _RUNIN_HOLD_S:
                break
            d_k = _goal_dist(seg.xs[k], seg.ys[k], goal_x)
            if d_k < deepest_dist:
                deepest = k
                deepest_dist = d_k

        # Hold check: stays near the circle for _RUNIN_HOLD_S (or to segment end,
        # requiring at least half the hold window of evidence)
        hold_end_idx = deepest
        held_until = seg.times[deepest]
        ok = True
        for k in range(deepest + 1, n):
            if seg.times[k] - seg.times[deepest] > _RUNIN_HOLD_S:
                break
            if _goal_dist(seg.xs[k], seg.ys[k], goal_x) > _RUNIN_HOLD_DIST:
                ok = False
                break
            hold_end_idx = k
            held_until = seg.times[k]
        if not ok or held_until - seg.times[deepest] < _RUNIN_HOLD_S / 2:
            continue

        return j, hold_end_idx

    return None


# ---------------------------------------------------------------------------
# Detector 3 — Tempogegenstoß (fast break)
# ---------------------------------------------------------------------------


def detect_tempogegenstoss(
    rows: list[dict[str, Any]],
    contexts: list[AttackContext],
) -> list[PlayEvent]:
    """
    The team centroid sprints from its own half into the opponent half.

    Works on per-frame team centroids instead of individual tracks, which makes
    it immune to track fragmentation — the most robust of the three detectors.

    During a fast break *both* centroids move fast (the defence sprints back),
    so centroid motion alone cannot tell counter from retreat. The attack
    context shortly after the run disambiguates: the countering team is the
    attacking team at the goal it ran towards, the retreating team is not.
    """
    # Build per-team centroid series on the frame grid
    per_frame: dict[int, dict[str, list[tuple[float, float]]]] = {}
    frame_times: dict[int, float] = {}
    for r in rows:
        team = str(r["team"])
        if team not in ("A", "B"):
            continue
        fid = int(r["frame_id"])
        per_frame.setdefault(fid, {}).setdefault(team, []).append((float(r["x"]), float(r["y"])))
        frame_times[fid] = float(r["timestamp_s"])

    events: list[PlayEvent] = []
    for team in ("A", "B"):
        frames: list[int] = []
        times: list[float] = []
        cxs: list[float] = []
        for fid in sorted(per_frame):
            positions = per_frame[fid].get(team, [])
            if len(positions) >= _BREAK_MIN_PLAYERS:
                frames.append(fid)
                times.append(frame_times[fid])
                cxs.append(sum(x for x, _ in positions) / len(positions))

        if len(cxs) < _MIN_SEGMENT_POINTS:
            continue
        cxs = _moving_average(cxs, _SMOOTH_WINDOW)
        events.extend(_centroid_runs(team, frames, times, cxs, contexts))

    return events


def _is_attacking_after(
    contexts: list[AttackContext], team: str, goal_x: float, t_end: float
) -> bool:
    """
    True if the team holds the attack at goal_x in a context shortly after t_end.

    A counter ends near the attacked goal; the next positional context there
    must name this team as the attacker. Without any context (e.g. the counter
    ends in an immediate shot and turnover) the run is kept — the geometric
    predicate alone already rules out most non-break movement.
    """
    for ctx in contexts:
        if ctx.end_s <= t_end or ctx.start_s > t_end + _BREAK_CONTEXT_LOOKAHEAD_S:
            continue
        return ctx.attacking_team == team and ctx.goal_x == goal_x
    return True


def _centroid_runs(
    team: str,
    frames: list[int],
    times: list[float],
    cxs: list[float],
    contexts: list[AttackContext],
) -> list[PlayEvent]:
    """Extract sustained high-speed centroid runs for one team."""
    events: list[PlayEvent] = []
    n = len(times)
    i = 0
    while i < n - 1:
        for direction in (1.0, -1.0):
            run_end = i
            last_fast = i
            # Extend the run while signed speed stays high (brief dips allowed)
            for k in range(i + 1, n):
                dt = times[k] - times[k - 1]
                if dt <= 0 or dt > _BREAK_DIP_TOLERANCE_S * 2:
                    break
                speed = direction * (cxs[k] - cxs[k - 1]) / dt
                if speed >= _BREAK_MIN_SPEED:
                    run_end = k
                    last_fast = k
                elif times[k] - times[last_fast] > _BREAK_DIP_TOLERANCE_S:
                    break

            displacement = direction * (cxs[run_end] - cxs[i])
            duration = times[run_end] - times[i]
            goal_x = COURT_LENGTH if direction > 0 else 0.0
            start_own_half = (
                cxs[i] < _BREAK_START_OWN_HALF_X
                if direction > 0
                else cxs[i] > _BREAK_START_OWN_HALF_X
            )
            crossed_mid = (
                cxs[run_end] > _BREAK_START_OWN_HALF_X + _BREAK_CROSS_MARGIN
                if direction > 0
                else cxs[run_end] < _BREAK_START_OWN_HALF_X - _BREAK_CROSS_MARGIN
            )

            if (
                displacement >= _BREAK_MIN_DISPLACEMENT
                and 0 < duration <= _BREAK_MAX_DURATION_S
                and start_own_half
                and crossed_mid
                and displacement / duration <= _BREAK_MAX_SPEED
                and _is_attacking_after(contexts, team, goal_x, times[run_end])
            ):
                mean_speed = displacement / duration
                confidence = min(
                    0.95, 0.5 + 0.2 * min(1.0, mean_speed / 4.0) + 0.2 * (displacement / 30.0)
                )
                centroid_points = [
                    [round(times[k], 2), round(cxs[k], 2), round(COURT_WIDTH / 2, 2)]
                    for k in range(i, run_end + 1)
                ]
                if len(centroid_points) > _TRAJECTORY_MAX_POINTS:
                    stride = (len(centroid_points) - 1) / (_TRAJECTORY_MAX_POINTS - 1)
                    centroid_points = [
                        centroid_points[round(s * stride)] for s in range(_TRAJECTORY_MAX_POINTS)
                    ]
                events.append(
                    PlayEvent(
                        play_type="tempogegenstoss",
                        team=team,
                        start_frame=frames[i],
                        end_frame=frames[run_end],
                        start_time_s=round(times[i], 3),
                        end_time_s=round(times[run_end], 3),
                        confidence=round(confidence, 3),
                        track_ids=[],
                        details={
                            "goal_x": goal_x,
                            "distance_m": round(displacement, 1),
                            "mean_speed_ms": round(mean_speed, 2),
                            # track_id -1 marks the team centroid for the UI
                            "tracks": [{"track_id": -1, "points": centroid_points}],
                        },
                    )
                )
                i = run_end  # skip past this run
                break
        i += 1

    return events


# ---------------------------------------------------------------------------
# Post-processing + top-level entry point
# ---------------------------------------------------------------------------


def merge_events(events: list[PlayEvent], merge_gap_s: float = _MERGE_GAP_S) -> list[PlayEvent]:
    """
    Merge same-type, same-team events that overlap or nearly touch.

    Fragmented tracks produce duplicate detections of the same real play (the
    same two players may appear under several track_id pairs); merging by time
    keeps one event per real-world occurrence.
    """
    events = sorted(events, key=lambda e: (e.play_type, e.team, e.start_time_s))
    merged: list[PlayEvent] = []
    for event in events:
        last = merged[-1] if merged else None
        if (
            last is not None
            and last.play_type == event.play_type
            and last.team == event.team
            and event.start_time_s <= last.end_time_s + merge_gap_s
        ):
            last.end_time_s = max(last.end_time_s, event.end_time_s)
            last.end_frame = max(last.end_frame, event.end_frame)
            # Keep the higher-confidence event's details (trajectories)
            if event.confidence > last.confidence:
                last.details = event.details
            last.confidence = max(last.confidence, event.confidence)
            for tid in event.track_ids:
                if tid not in last.track_ids:
                    last.track_ids.append(tid)
        else:
            merged.append(event)

    merged.sort(key=lambda e: e.start_time_s)
    return merged


def detect_plays(
    rows: list[dict[str, Any]],
) -> list[PlayEvent]:
    """
    Run all play detectors on one match worth of court-mapped player rows.

    Args:
        rows: per-player per-frame dicts with keys
              frame_id, timestamp_s, track_id, team, x, y
              (court-mapped positions only — filter court_x IS NOT NULL in SQL)

    Returns:
        Merged, time-ordered PlayEvent list (event_id is assigned by the writer).
    """
    if not rows:
        return []

    segments = build_segments(rows)
    contexts = infer_attack_contexts(rows)
    frame_positions = _frame_positions(rows)

    events: list[PlayEvent] = []
    events.extend(detect_kreuzen(segments, contexts, frame_positions))
    events.extend(detect_einlaeufer(segments, contexts))
    events.extend(detect_tempogegenstoss(rows, contexts))

    return merge_events(events)

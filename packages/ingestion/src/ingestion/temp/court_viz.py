"""2D court visualizer — draws a top-down handball court with player positions.

Renders a bird's-eye-view image of the handball court (40m x 20m) with
player dots color-coded by team and an optional ball marker.
"""

import cv2
import numpy as np

# Court dimensions (metres)
COURT_LENGTH = 40.0
COURT_WIDTH = 20.0

# Visualisation canvas settings
CANVAS_W = 800  # pixels
CANVAS_H = 400  # pixels
MARGIN = 40  # pixels around the court

# Derived scale: metres → pixels
_COURT_PX_W = CANVAS_W - 2 * MARGIN
_COURT_PX_H = CANVAS_H - 2 * MARGIN
_SCALE_X = _COURT_PX_W / COURT_LENGTH
_SCALE_Y = _COURT_PX_H / COURT_WIDTH

# Colors (BGR)
BG_COLOR = (40, 40, 40)
COURT_COLOR = (80, 120, 60)
LINE_COLOR = (255, 255, 255)
TEAM_COLORS = {
    "A": (255, 100, 0),
    "B": (0, 100, 255),
    "unknown": (180, 180, 180),
}
BALL_COLOR = (0, 255, 255)

# Class-based colors (consistent with video_homography.py)
CLASS_COLORS = {
    "player": (0, 255, 255),
    "person": (0, 255, 255),
    "goalkeeper": (0, 180, 255),
    "referee": (255, 180, 0),
    "coach": (180, 255, 0),
    "ball": (0, 255, 0),
    "unknown": (180, 180, 180),
}


def _get_player_color(team_or_class):
    """Get color for a player. Prefers class-based color, falls back to team color."""
    if not team_or_class:
        team_or_class = "unknown"
    key = str(team_or_class).lower()
    if key in CLASS_COLORS:
        return CLASS_COLORS[key]
    if key in TEAM_COLORS:
        return TEAM_COLORS[key]
    # Stable fallback
    h = abs(hash(key))
    return (60 + (h % 180), 60 + ((h // 7) % 180), 60 + ((h // 17) % 180))


FONT = cv2.FONT_HERSHEY_SIMPLEX


def _m2px(mx: float, my: float) -> tuple[int, int]:
    """Convert court metres to canvas pixel coordinates."""
    px = int(MARGIN + mx * _SCALE_X)
    py = int(MARGIN + my * _SCALE_Y)
    return px, py


def _draw_arc_m(
    canvas: np.ndarray,
    center_x: float,
    center_y: float,
    radius_m: float,
    start_deg: float,
    end_deg: float,
    color: tuple[int, int, int],
    thickness: int = 2,
    steps: int = 40,
):
    angles = np.linspace(start_deg, end_deg, steps)
    pts = []
    for angle in angles:
        rad = np.deg2rad(angle)
        x = center_x + radius_m * np.cos(rad)
        y = center_y + radius_m * np.sin(rad)
        pts.append(_m2px(x, y))
    cv2.polylines(canvas, [np.array(pts, dtype=np.int32)], False, color, thickness)


def _draw_dashed_arc_m(
    canvas: np.ndarray,
    center_x: float,
    center_y: float,
    radius_m: float,
    start_deg: float,
    end_deg: float,
    color: tuple[int, int, int],
    thickness: int = 2,
    dash_deg: float = 5.0,
    gap_deg: float = 5.0,
    steps: int = 16,
):
    angle = start_deg
    while angle < end_deg:
        angle2 = min(angle + dash_deg, end_deg)
        angles = np.linspace(angle, angle2, steps)
        pts = []
        for current in angles:
            rad = np.deg2rad(current)
            x = center_x + radius_m * np.cos(rad)
            y = center_y + radius_m * np.sin(rad)
            pts.append(_m2px(x, y))
        if len(pts) >= 2:
            cv2.polylines(canvas, [np.array(pts, dtype=np.int32)], False, color, thickness)
        angle += dash_deg + gap_deg


def _draw_dashed_line_m(
    canvas: np.ndarray,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    color: tuple[int, int, int],
    thickness: int = 2,
    dash_len_px: int = 10,
    gap_len_px: int = 8,
):
    p1 = np.array(_m2px(x1, y1), dtype=float)
    p2 = np.array(_m2px(x2, y2), dtype=float)
    v = p2 - p1
    length = float(np.hypot(v[0], v[1]))
    if length <= 0:
        return
    direction = v / length
    pos = 0.0
    while pos < length:
        seg_end = min(pos + dash_len_px, length)
        a = p1 + direction * pos
        b = p1 + direction * seg_end
        cv2.line(canvas, tuple(a.astype(int)), tuple(b.astype(int)), color, thickness)
        pos += dash_len_px + gap_len_px


def _draw_zones(canvas: np.ndarray, alpha: float = 0.15):
    """Draw court zones with rounded 6m/9m boundaries for analysis.

    The blend is applied only inside the court area so the outer background
    remains unchanged.
    """
    court_view = canvas[MARGIN : MARGIN + _COURT_PX_H, MARGIN : MARGIN + _COURT_PX_W]
    yy, xx = np.indices(court_view.shape[:2], dtype=np.float32)
    x_m = xx / _SCALE_X
    y_m = yy / _SCALE_Y

    def _half_width_for_radius(radius_m: float) -> np.ndarray:
        half_width = np.zeros_like(y_m, dtype=np.float32)
        upper = (y_m >= 8.5 - radius_m) & (y_m <= 8.5)
        middle = (y_m >= 8.5) & (y_m <= 11.5)
        lower = (y_m > 11.5) & (y_m <= 11.5 + radius_m)

        if np.any(upper):
            half_width[upper] = np.sqrt(
                np.maximum(radius_m * radius_m - (y_m[upper] - 8.5) ** 2, 0.0)
            )
        if np.any(middle):
            half_width[middle] = radius_m
        if np.any(lower):
            half_width[lower] = np.sqrt(
                np.maximum(radius_m * radius_m - (y_m[lower] - 11.5) ** 2, 0.0)
            )
        return half_width

    half_6 = _half_width_for_radius(6.0)
    half_9 = _half_width_for_radius(9.0)

    left_goal = x_m <= half_6
    right_goal = x_m >= (COURT_LENGTH - half_6)
    left_zone_6_9 = (x_m > half_6) & (x_m <= half_9)
    right_zone_6_9 = (x_m < (COURT_LENGTH - half_6)) & (x_m >= (COURT_LENGTH - half_9))
    open_field = ~(left_goal | right_goal | left_zone_6_9 | right_zone_6_9)

    zone_layers = [
        (open_field, (150, 200, 100)),
        ((left_zone_6_9 | right_zone_6_9), (100, 200, 200)),
        ((left_goal | right_goal), (200, 150, 100)),
    ]

    for mask, color in zone_layers:
        if not np.any(mask):
            continue
        base = court_view[mask].astype(np.float32)
        tint = np.array(color, dtype=np.float32)
        court_view[mask] = np.clip(base * (1.0 - alpha) + tint * alpha, 0, 255).astype(np.uint8)


def _draw_court_fill(canvas: np.ndarray):
    """Draw the court surface without markings."""
    tl = _m2px(0, 0)
    br = _m2px(COURT_LENGTH, COURT_WIDTH)
    cv2.rectangle(canvas, tl, br, COURT_COLOR, -1)


def _draw_court_markings(canvas: np.ndarray):
    """Draw the handball court outline and markings."""
    tl = _m2px(0, 0)
    br = _m2px(COURT_LENGTH, COURT_WIDTH)
    cv2.rectangle(canvas, tl, br, LINE_COLOR, 2)

    # Center line
    ct = _m2px(COURT_LENGTH / 2, 0)
    cb = _m2px(COURT_LENGTH / 2, COURT_WIDTH)
    cv2.line(canvas, ct, cb, LINE_COLOR, 1)

    # 6m line: two quarter-circles around goal posts + connecting segment.
    _draw_arc_m(canvas, 0.0, 8.5, 6.0, -90, 0, LINE_COLOR, 2)
    _draw_arc_m(canvas, 0.0, 11.5, 6.0, 0, 90, LINE_COLOR, 2)
    cv2.line(canvas, _m2px(6.0, 8.5), _m2px(6.0, 11.5), LINE_COLOR, 2)

    _draw_arc_m(canvas, 40.0, 8.5, 6.0, -90, -180, LINE_COLOR, 2)
    _draw_arc_m(canvas, 40.0, 11.5, 6.0, 180, 90, LINE_COLOR, 2)
    cv2.line(canvas, _m2px(34.0, 8.5), _m2px(34.0, 11.5), LINE_COLOR, 2)

    # 9m line: same construction as 6m, but dashed and clipped at side lines.
    goal_post_top_y = 8.5
    goal_post_bottom_y = 11.5
    radius_9m = 9.0
    angle_clip = np.degrees(np.arcsin(goal_post_top_y / radius_9m))

    _draw_dashed_arc_m(canvas, 0.0, goal_post_top_y, radius_9m, -angle_clip, 0.0, LINE_COLOR, 2)
    _draw_dashed_arc_m(canvas, 0.0, goal_post_bottom_y, radius_9m, 0.0, angle_clip, LINE_COLOR, 2)
    _draw_dashed_line_m(canvas, 9.0, goal_post_top_y, 9.0, goal_post_bottom_y, LINE_COLOR, 2)

    _draw_dashed_arc_m(
        canvas, 40.0, goal_post_top_y, radius_9m, 180.0, 180.0 + angle_clip, LINE_COLOR, 2
    )
    _draw_dashed_arc_m(
        canvas, 40.0, goal_post_bottom_y, radius_9m, 180.0 - angle_clip, 180.0, LINE_COLOR, 2
    )
    _draw_dashed_line_m(canvas, 31.0, goal_post_top_y, 31.0, goal_post_bottom_y, LINE_COLOR, 2)

    # Goal rectangles (3m wide)
    for goal_x in [0.0, COURT_LENGTH]:
        top = _m2px(goal_x, COURT_WIDTH / 2 - 1.5)
        bot = _m2px(goal_x, COURT_WIDTH / 2 + 1.5)
        if goal_x == 0:
            g_tl = (top[0] - 12, top[1])
            g_br = (bot[0], bot[1])
        else:
            g_tl = (top[0], top[1])
            g_br = (bot[0] + 12, bot[1])
        cv2.rectangle(canvas, g_tl, g_br, LINE_COLOR, 2)

    # 7m marks
    for x7 in [7.0, COURT_LENGTH - 7.0]:
        p_top = _m2px(x7, 9.5)
        p_bottom = _m2px(x7, 10.5)
        cv2.line(canvas, p_top, p_bottom, LINE_COLOR, 2)

    # 4m points
    for x4 in [4.0, COURT_LENGTH - 4.0]:
        pt = _m2px(x4, COURT_WIDTH / 2)
        cv2.circle(canvas, pt, 3, BALL_COLOR, -1)

    # Dimension labels
    cv2.putText(canvas, "40m", _m2px(COURT_LENGTH / 2 - 1.5, -1.5), FONT, 0.35, LINE_COLOR, 1)
    cv2.putText(canvas, "20m", (5, MARGIN + _COURT_PX_H // 2), FONT, 0.35, LINE_COLOR, 1)


def _draw_court_base(canvas: np.ndarray):
    """Draw the court surface and all markings."""
    _draw_court_fill(canvas)
    _draw_court_markings(canvas)


def render_court(
    players: list[dict],
    ball: dict | None = None,
    frame_id: int = 0,
    timestamp_s: float = 0.0,
    show_zones: bool = False,
) -> np.ndarray:
    """Render a single frame of the 2D court with player positions.

    Args:
        players: list of dicts with 'court_pos' [x, y], 'team', 'track_id'
        ball: dict with 'court_pos' [x, y] or None
        frame_id: for HUD display
        timestamp_s: for HUD display
        show_zones: if True, highlight tactical zones with semi-transparent overlays

    Returns:
        BGR image (CANVAS_H x CANVAS_W)
    """
    canvas = np.full((CANVAS_H, CANVAS_W, 3), BG_COLOR, dtype=np.uint8)
    _draw_court_fill(canvas)

    # Draw zone overlays if requested
    if show_zones:
        _draw_zones(canvas, alpha=0.15)

    _draw_court_markings(canvas)

    # Draw players
    for p in players:
        cp = p.get("court_pos")
        if cp is None:
            continue
        mx, my = cp
        if not (-5 <= mx <= COURT_LENGTH + 5 and -5 <= my <= COURT_WIDTH + 5):
            continue
        px, py = _m2px(mx, my)
        # Use class_name if available (for consistent coloring), else team
        color_key = p.get("class_name") or p.get("team", "unknown")
        color = _get_player_color(color_key)
        cv2.circle(canvas, (px, py), 7, color, -1)
        cv2.circle(canvas, (px, py), 7, (255, 255, 255), 1)
        tid = p.get("track_id", "?")
        cv2.putText(canvas, str(tid), (px + 9, py + 4), FONT, 0.32, color, 1)

    # Draw ball
    if ball and ball.get("court_pos"):
        bx, by = ball["court_pos"]
        bpx, bpy = _m2px(bx, by)
        cv2.circle(canvas, (bpx, bpy), 5, BALL_COLOR, -1)
        cv2.circle(canvas, (bpx, bpy), 5, (255, 255, 255), 1)

    # HUD
    cv2.putText(
        canvas,
        f"Frame {frame_id} | {timestamp_s:.1f}s | Players on court: {len([p for p in players if p.get('court_pos')])}",
        (MARGIN, CANVAS_H - 10),
        FONT,
        0.35,
        (200, 200, 200),
        1,
    )

    return canvas

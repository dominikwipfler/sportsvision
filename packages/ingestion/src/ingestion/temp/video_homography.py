"""Frameweise Homographie-Schaetzung fuer Videos.

Pipeline:
1) Keypoints pro Frame mit YOLO-Pose erkennen
2) Homographie aus erkannten Keypoints schaetzen
3) Bei Fehlschlag letzte gueltige Matrix als Fallback nutzen
4) Optional eine Top-Down-Ansicht rendern
5) Optional Matrizen/Statistiken als JSONL speichern
"""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

try:
    from .court_reference import COURT_REFERENCE
    from .court_viz import render_court
    from .homography import estimate_homography
    from .infer_in_image import draw_keypoints, predict_keypoints
except ImportError:
    from court_reference import COURT_REFERENCE
    from court_viz import render_court
    from homography import estimate_homography
    from infer_in_image import draw_keypoints, predict_keypoints

REPO_ROOT = Path(__file__).resolve().parents[2]


def detect_players(
    player_model,
    frame,
    conf_thresh=0.3,
    use_tracking=True,
    tracker_cfg="bytetrack.yaml",
    imgsz=640,
):
    """Run player detection on a frame and return foot-point positions.

    Uses the bottom-center of each bounding box as the player's ground position,
    which is the best approximation for field-plane projection.

    Returns:
        list of dicts: [{'pixel_pos': (x, y), 'bbox_xyxy': [x1, y1, x2, y2], 'conf': float, ...}, ...]
    """
    if use_tracking:
        # Persist track state inside the model so IDs are stable across frames.
        results = player_model.track(
            frame,
            conf=conf_thresh,
            persist=True,
            tracker=tracker_cfg,
            imgsz=imgsz,
            verbose=False,
        )
    else:
        results = player_model(frame, conf=conf_thresh, imgsz=imgsz, verbose=False)
    players = []
    if not results or results[0].boxes is None:
        return players
    boxes = results[0].boxes
    class_names = results[0].names if hasattr(results[0], "names") else {}
    for _i, box in enumerate(boxes):
        if float(box.conf[0]) < conf_thresh:
            continue
        x1, y1, x2, y2 = box.xyxy[0].cpu().numpy()
        # Foot point: bottom-center of bounding box
        foot_x = float((x1 + x2) / 2)
        foot_y = float(y2)
        track_id = int(box.id[0]) if box.id is not None else None
        class_id = int(box.cls[0]) if box.cls is not None else None
        class_name = class_names.get(class_id, "unknown") if class_id is not None else "unknown"
        players.append(
            {
                "pixel_pos": (foot_x, foot_y),
                "bbox_xyxy": [float(x1), float(y1), float(x2), float(y2)],
                "conf": float(box.conf[0]),
                "track_id": track_id,
                "class_id": class_id,
                "class_name": class_name,
            }
        )
    return players


def project_players_to_field(players, h_matrix):
    """Transform player pixel positions to field coordinates using homography h_matrix.

    Returns:
        list of dicts: same as input but with added 'court_pos': [x_m, y_m]
    """
    if not players or h_matrix is None:
        for p in players:
            p["court_pos"] = None
        return players

    pts = np.array(
        [[p["pixel_pos"][0], p["pixel_pos"][1]] for p in players], dtype=np.float32
    ).reshape(-1, 1, 2)
    field_pts = cv2.perspectiveTransform(pts, h_matrix).reshape(-1, 2)
    for p, (mx, my) in zip(players, field_pts, strict=False):
        p["court_pos"] = [float(mx), float(my)]
    return players


def assign_compact_display_ids(players, state, frame_idx, max_ids=14, ttl_frames=90):
    """Assign compact display IDs (1..max_ids) to tracker IDs.

    Internal tracker IDs can become large over time; this keeps visualization stable
    and bounded for human-readable overlays.
    """
    track_map = state["track_to_slot"]
    slot_map = state["slot_to_track"]
    last_seen = state["last_seen"]

    stale_tracks = [tid for tid, seen_idx in last_seen.items() if frame_idx - seen_idx > ttl_frames]
    for tid in stale_tracks:
        slot = track_map.pop(tid, None)
        if slot is not None:
            slot_map.pop(slot, None)
        last_seen.pop(tid, None)

    for p in players:
        tid = p.get("track_id")
        if tid is None:
            p["display_id"] = None
            continue

        if tid in track_map:
            slot = track_map[tid]
            p["display_id"] = slot
            last_seen[tid] = frame_idx
            continue

        free_slots = [s for s in range(1, max_ids + 1) if s not in slot_map]
        if free_slots:
            slot = free_slots[0]
            track_map[tid] = slot
            slot_map[slot] = tid
            last_seen[tid] = frame_idx
            p["display_id"] = slot
        else:
            # More active tracks than expected player count.
            p["display_id"] = None

    return players


FIELD_LENGTH_M = 40.0
FIELD_WIDTH_M = 20.0


def _to_serializable_matrix(matrix):
    if matrix is None:
        return None
    return [[float(v) for v in row] for row in matrix]


def _homography_jitter(prev_h, curr_h):
    if prev_h is None or curr_h is None:
        return None
    return float(np.linalg.norm(curr_h - prev_h, ord="fro"))


def _draw_status(frame, text, color, subtext=None):
    out = frame.copy()
    box_h = 70 if not subtext else 100
    cv2.rectangle(out, (10, 10), (960, 10 + box_h), (0, 0, 0), -1)
    cv2.putText(out, text, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2, cv2.LINE_AA)
    if subtext:
        cv2.putText(
            out, subtext, (20, 86), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1, cv2.LINE_AA
        )
    return out


def _get_color_for_class(class_name):
    """Get stable color for a given class name."""
    class_colors = {
        "player": (0, 255, 255),
        "person": (0, 255, 255),
        "goalkeeper": (0, 180, 255),
        "referee": (255, 180, 0),
        "coach": (180, 255, 0),
        "ball": (0, 255, 0),
        "unknown": (180, 180, 180),
    }
    key = (class_name or "unknown").lower()
    if key in class_colors:
        return class_colors[key]
    # Stable fallback color derived from class name.
    h = abs(hash(key))
    return (60 + (h % 180), 60 + ((h // 7) % 180), 60 + ((h // 17) % 180))


def _build_detection_summary(detected_players):
    """Build a compact summary string of recognized classes for HUD display."""
    if not detected_players:
        return "Erkannt: keine Spieler"

    counts = {}
    for p in detected_players:
        cls = p.get("class_name") or "unknown"
        counts[cls] = counts.get(cls, 0) + 1

    parts = [f"{cls}={cnt}" for cls, cnt in sorted(counts.items())]
    return "Erkannt: " + ", ".join(parts)


def _draw_player_boxes(frame, detected_players):
    """Draw player bounding boxes with confidence and ID on a frame."""
    out = frame.copy()

    for p in detected_players:
        bbox = p.get("bbox_xyxy")
        if not bbox or len(bbox) != 4:
            continue
        x1, y1, x2, y2 = [int(v) for v in bbox]
        class_name = p.get("class_name", "player")
        color = _get_color_for_class(class_name)
        cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)

        shown_id = p.get("display_id") if p.get("display_id") is not None else p.get("track_id")
        conf = p.get("conf")
        if shown_id is not None and conf is not None:
            label = f"{class_name} | ID {shown_id} | {conf:.2f}"
        elif conf is not None:
            label = f"{class_name} | {conf:.2f}"
        elif shown_id is not None:
            label = f"{class_name} | ID {shown_id}"
        else:
            label = class_name

        (tw, th), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        text_y1 = max(0, y1 - th - baseline - 4)
        text_y2 = max(th + baseline + 4, y1)
        cv2.rectangle(out, (x1, text_y1), (x1 + tw + 6, text_y2), color, -1)
        cv2.putText(
            out,
            label,
            (x1 + 3, text_y2 - baseline - 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (0, 0, 0),
            1,
            cv2.LINE_AA,
        )
    return out


def _build_metric_to_pixel_transform(width_px, height_px):
    sx = width_px / FIELD_LENGTH_M
    sy = height_px / FIELD_WIDTH_M
    return np.array(
        [
            [sx, 0.0, 0.0],
            [0.0, sy, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def _overlay_pip(base, panel, margin=16, position="bottom-center", alpha=0.7):
    """Overlay a smaller panel image onto base as picture-in-picture.

    Args:
        base: background frame
        panel: overlay frame
        margin: margin from edges in pixels
        position: "top-left", "top-right", "bottom-left", "bottom-right", "bottom-center"
        alpha: transparency level (0.0=fully transparent, 1.0=fully opaque)
    """
    out = base.copy()
    bh, bw = out.shape[:2]
    ph, pw = panel.shape[:2]
    if ph >= bh or pw >= bw:
        return out

    # Calculate position
    if position == "top-left":
        x0, y0 = margin, margin
    elif position == "top-right":
        x0, y0 = bw - pw - margin, margin
    elif position == "bottom-left":
        x0, y0 = margin, bh - ph - margin
    elif position == "bottom-right":
        x0, y0 = bw - pw - margin, bh - ph - margin
    elif position == "bottom-center":
        x0 = (bw - pw) // 2
        y0 = bh - ph - margin
    else:
        x0, y0 = bw - pw - margin, margin

    x0 = max(0, min(x0, bw - pw))
    y0 = max(0, min(y0, bh - ph))

    # Blend with alpha transparency
    overlay_region = out[y0 : y0 + ph, x0 : x0 + pw].astype(np.float32)
    panel_region = panel.astype(np.float32)
    blended = (alpha * panel_region + (1.0 - alpha) * overlay_region).astype(np.uint8)
    out[y0 : y0 + ph, x0 : x0 + pw] = blended

    # Draw border
    cv2.rectangle(out, (x0 - 1, y0 - 1), (x0 + pw + 1, y0 + ph + 1), (255, 255, 255), 1)
    return out


def process_video(
    model,
    input_path,
    output_path,
    conf_thresh=0.25,
    min_points=4,
    use_fallback=True,
    topdown_width=1000,
    topdown_height=500,
    render_mode="topdown",
    pip_scale=0.45,
    pip_margin=16,
    pip_position="bottom-center",
    pip_alpha=0.7,
    player_model=None,
    player_conf=0.3,
    player_tracking=True,
    player_tracker_cfg="bytetrack.yaml",
    player_imgsz=640,
    max_display_ids=14,
    display_id_ttl=90,
    show_pip_keypoints=True,
    show_video_keypoints=False,
    show_zones=False,
    log_path=None,
):
    cap = cv2.VideoCapture(str(input_path))
    if not cap.isOpened():
        raise OSError(f"Video konnte nicht geoeffnet werden: {input_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0

    src_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    src_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    out_size = (src_width, src_height) if render_mode == "pip" else (topdown_width, topdown_height)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(
        str(output_path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        out_size,
    )
    if not writer.isOpened():
        cap.release()
        raise OSError(f"Ausgabevideo konnte nicht erstellt werden: {output_path}")

    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_handle = log_path.open("w", encoding="utf-8")
    else:
        log_handle = None

    metric_to_pixel = _build_metric_to_pixel_transform(topdown_width, topdown_height)

    frame_idx = 0
    valid_h_count = 0
    fallback_count = 0
    no_h_count = 0
    last_h = None
    prev_used_h = None
    display_id_state = {
        "track_to_slot": {},
        "slot_to_track": {},
        "last_seen": {},
    }

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            points, det_conf = predict_keypoints(model, frame, conf_thresh=conf_thresh)
            valid_points = sum(1 for p in points if p is not None)

            h_new = None
            h_details = None
            source = "none"

            if valid_points >= min_points:
                h_details = estimate_homography(points, COURT_REFERENCE, return_details=True)
                h_new = h_details["H"]

            if h_new is not None:
                last_h = h_new
                h_used = h_new
                source = "new"
                valid_h_count += 1
            elif use_fallback and last_h is not None:
                h_used = last_h
                source = "fallback"
                fallback_count += 1
            else:
                h_used = None
                no_h_count += 1

            jitter = _homography_jitter(prev_used_h, h_used)
            if h_used is not None:
                prev_used_h = h_used

            # --- Player detection ---
            detected_players = []
            if player_model is not None:
                detected_players = detect_players(
                    player_model,
                    frame,
                    conf_thresh=player_conf,
                    use_tracking=player_tracking,
                    tracker_cfg=player_tracker_cfg,
                    imgsz=player_imgsz,
                )
                if h_used is not None:
                    detected_players = project_players_to_field(detected_players, h_used)
                if player_tracking:
                    detected_players = assign_compact_display_ids(
                        detected_players,
                        display_id_state,
                        frame_idx,
                        max_ids=max_display_ids,
                        ttl_frames=display_id_ttl,
                    )

            status = (
                f"Frame {frame_idx} | H:{source} | KP:{valid_points}/24 | P:{len(detected_players)}"
            )

            if render_mode == "pip":
                # Main panel: keep keypoints hidden by default (court detection runs in background).
                if show_video_keypoints:
                    main_panel = draw_keypoints(frame, points, draw_indices=True, draw_names=False)
                else:
                    main_panel = frame.copy()

                # Draw player detections as bounding boxes with confidence labels.
                main_panel = _draw_player_boxes(main_panel, detected_players)

                status_color = (
                    (0, 255, 0)
                    if source == "new"
                    else (0, 200, 255)
                    if source == "fallback"
                    else (0, 0, 255)
                )
                det_summary = _build_detection_summary(detected_players)
                main_panel = _draw_status(main_panel, status, status_color, subtext=det_summary)

                # Court panel: 2D field with projected keypoints + players
                court_keypoints = []
                if show_pip_keypoints and h_used is not None:
                    src_pts = []
                    src_idx = []
                    for i, pt in enumerate(points):
                        if pt is not None:
                            src_pts.append([float(pt[0]), float(pt[1])])
                            src_idx.append(i)
                    if src_pts:
                        arr = np.array(src_pts, dtype=np.float32).reshape(-1, 1, 2)
                        field_pts = cv2.perspectiveTransform(arr, h_used).reshape(-1, 2)
                        for idx, (mx, my) in zip(src_idx, field_pts, strict=False):
                            court_keypoints.append(
                                {
                                    "court_pos": [float(mx), float(my)],
                                    "team": "keypoint",
                                    "track_id": idx,
                                }
                            )

                # Players with valid court positions (pass class_name for color in 2D view)
                court_players_for_viz = [
                    {
                        "court_pos": p["court_pos"],
                        "team": p.get("class_name", "unknown"),
                        "track_id": p.get("display_id")
                        if p.get("display_id") is not None
                        else p.get("track_id"),
                        "class_name": p.get("class_name", "unknown"),
                    }
                    for p in detected_players
                    if p.get("court_pos") is not None
                ]

                timestamp_s = frame_idx / fps if fps > 0 else 0.0
                court_img = render_court(
                    court_players_for_viz + court_keypoints,
                    frame_id=frame_idx,
                    timestamp_s=timestamp_s,
                    show_zones=show_zones,
                )

                # Scale court panel for PiP overlay
                pip_w = max(300, int(src_width * pip_scale))
                pip_h = int(round(pip_w * court_img.shape[0] / court_img.shape[1]))
                court_small = cv2.resize(court_img, (pip_w, pip_h), interpolation=cv2.INTER_AREA)

                rendered = _overlay_pip(
                    main_panel,
                    court_small,
                    margin=pip_margin,
                    position=pip_position,
                    alpha=pip_alpha,
                )

            elif h_used is not None:
                img_to_topdown = metric_to_pixel @ h_used
                topdown = cv2.warpPerspective(
                    frame, img_to_topdown, (topdown_width, topdown_height)
                )
                color = (0, 255, 0) if source == "new" else (0, 200, 255)
                rendered = _draw_status(topdown, status, color)
            else:
                blank = np.zeros((topdown_height, topdown_width, 3), dtype=np.uint8)
                rendered = _draw_status(blank, status, (0, 0, 255))

            writer.write(rendered)

            if log_handle is not None:
                # Build detailed player list for analysis
                players_list = []
                for p in detected_players:
                    player_entry = {
                        "track_id": p.get("track_id"),
                        "display_id": p.get("display_id"),
                        "class_name": p.get("class_name", "unknown"),
                        "class_id": p.get("class_id"),
                        "conf": p.get("conf"),
                        "bbox_xyxy": {
                            "x1": p.get("bbox_xyxy")[0],
                            "y1": p.get("bbox_xyxy")[1],
                            "x2": p.get("bbox_xyxy")[2],
                            "y2": p.get("bbox_xyxy")[3],
                        }
                        if p.get("bbox_xyxy")
                        else None,
                        "pixel_pos": {"x": p["pixel_pos"][0], "y": p["pixel_pos"][1]}
                        if p.get("pixel_pos")
                        else None,
                        "court_pos": {"x": p.get("court_pos")[0], "y": p.get("court_pos")[1]}
                        if p.get("court_pos")
                        else None,
                        "team": None,  # Placeholder for team classification (to be filled by team classification model)
                    }
                    players_list.append(player_entry)

                log_row = {
                    "frame": frame_idx,
                    "timestamp_s": frame_idx / fps if fps > 0 else 0.0,
                    "valid_keypoints": valid_points,
                    "det_conf": float(det_conf) if det_conf is not None else None,
                    "homography_source": source,
                    "num_correspondences": h_details["num_points"] if h_details is not None else 0,
                    "inlier_count": h_details["inlier_count"] if h_details is not None else 0,
                    "inlier_ratio": h_details["inlier_ratio"] if h_details is not None else 0.0,
                    "mean_reprojection_error": h_details["mean_reprojection_error"]
                    if h_details is not None
                    else None,
                    "median_reprojection_error": h_details["median_reprojection_error"]
                    if h_details is not None
                    else None,
                    "homography_jitter": jitter,
                    "homography": _to_serializable_matrix(h_used),
                    "homography_new": _to_serializable_matrix(h_new),
                    "players_detected": len(detected_players),
                    "players_on_field": len(
                        [p for p in detected_players if p.get("court_pos") is not None]
                    ),
                    "players": players_list,
                }
                log_handle.write(json.dumps(log_row, ensure_ascii=True) + "\n")

            frame_idx += 1

    finally:
        cap.release()
        writer.release()
        if log_handle is not None:
            log_handle.close()

    summary = {
        "frames_total": frame_idx,
        "frames_with_new_h": valid_h_count,
        "frames_with_fallback_h": fallback_count,
        "frames_without_h": no_h_count,
        "input": str(input_path),
        "output": str(output_path),
        "log": str(log_path) if log_path else None,
    }
    return summary


def main():
    parser = argparse.ArgumentParser(description="Video -> Top-Down via frameweiser Homographie")
    parser.add_argument(
        "--model_path", required=True, type=str, help="Pfad zum YOLO-Pose Modell (best.pt)"
    )
    parser.add_argument("--input_path", required=True, type=str, help="Pfad zum Eingabevideo")
    parser.add_argument(
        "--output_path", required=True, type=str, help="Pfad zum Top-Down-Ausgabevideo"
    )
    parser.add_argument(
        "--conf", type=float, default=0.4, help="Konfidenz-Schwelle fuer Keypoint-Erkennung"
    )
    parser.add_argument(
        "--min_points", type=int, default=4, help="Minimum gueltiger Keypoints zur H-Schaetzung"
    )
    parser.add_argument(
        "--no_fallback",
        action="store_true",
        help="Fallback auf letzte gueltige Homographie deaktivieren",
    )
    parser.add_argument(
        "--topdown_width", type=int, default=1000, help="Breite der Top-Down-Ausgabe in Pixel"
    )
    parser.add_argument(
        "--topdown_height", type=int, default=500, help="Hoehe der Top-Down-Ausgabe in Pixel"
    )
    parser.add_argument(
        "--render_mode",
        type=str,
        default="pip",
        choices=["topdown", "pip"],
        help="Ausgabemodus: topdown (Vogelperspektive) oder pip (Bild-im-Bild mit 2D-Feld)",
    )
    parser.add_argument(
        "--pip_scale", type=float, default=0.45, help="Breite des PiP-Felds relativ zur Videobreite"
    )
    parser.add_argument(
        "--pip_margin", type=int, default=16, help="Abstand des PiP-Felds zum Rand in Pixel"
    )
    parser.add_argument(
        "--pip_position",
        type=str,
        default="bottom-center",
        choices=["top-right", "top-left", "bottom-right", "bottom-left", "bottom-center"],
        help="Position des PiP-Felds im Video",
    )
    parser.add_argument(
        "--pip_alpha",
        type=float,
        default=0.7,
        help="Transparenz des PiP-Felds (0.0=transparent, 1.0=opaque)",
    )
    parser.add_argument(
        "--player_model_path",
        required=True,
        type=str,
        help="Pfad zum Spieler-Detektionsmodell (player_detection.pt). Leer lassen zum Deaktivieren.",
    )
    parser.add_argument(
        "--player_conf", type=float, default=0.4, help="Konfidenz-Schwelle fuer Spieler-Erkennung"
    )
    parser.add_argument(
        "--no_player_detection", action="store_true", help="Spieler-Erkennung deaktivieren"
    )
    parser.add_argument(
        "--no_player_tracking",
        action="store_true",
        help="Tracking fuer persistente Spieler-IDs deaktivieren",
    )
    parser.add_argument(
        "--player_tracker",
        type=str,
        default="bytetrack.yaml",
        help="Tracker-Config fuer YOLO tracking (z.B. bytetrack.yaml)",
    )
    parser.add_argument(
        "--player_imgsz", type=int, default=1280, help="Inference Bildgroesse fuer Player-Detektion"
    )
    parser.add_argument(
        "--max_display_ids", type=int, default=14, help="Maximale kompakte Anzeige-IDs fuer Spieler"
    )
    parser.add_argument(
        "--display_id_ttl",
        type=int,
        default=120,
        help="Frames bis eine nicht mehr gesehene Anzeige-ID freigegeben wird",
    )
    parser.add_argument(
        "--hide_pip_keypoints", action="store_true", help="Keypoints im 2D-PiP-Feld nicht anzeigen"
    )
    parser.add_argument(
        "--show_video_keypoints",
        action="store_true",
        help="Keypoints auch im Hauptvideo einblenden (Debug)",
    )
    parser.add_argument(
        "--show_zones",
        action="store_true",
        help="Taktische Zonen (Torraum/6m-9m/Vorderfeld) im 2D-Feld farblich markieren",
    )
    parser.add_argument("--log_path", required=True, type=str, help="Pfad fuer JSONL-Log pro Frame")
    args = parser.parse_args()

    model_path = Path(args.model_path)
    input_path = Path(args.input_path)
    output_path = Path(args.output_path)
    log_path = Path(args.log_path) if args.log_path else None

    if not model_path.exists():
        raise FileNotFoundError(f"Modell nicht gefunden: {model_path}")
    if not input_path.exists():
        raise FileNotFoundError(f"Video nicht gefunden: {input_path}")
    if not 0.0 <= args.conf <= 1.0:
        raise ValueError(f"--conf muss zwischen 0.0 und 1.0 liegen, ist aber {args.conf}")
    if not 0.0 <= args.player_conf <= 1.0:
        raise ValueError(
            f"--player_conf muss zwischen 0.0 und 1.0 liegen, ist aber {args.player_conf}"
        )
    if args.min_points < 4:
        raise ValueError(f"--min_points muss >= 4 sein, ist aber {args.min_points}")
    if args.topdown_width <= 0 or args.topdown_height <= 0:
        raise ValueError("--topdown_width und --topdown_height muessen > 0 sein")
    if args.player_imgsz <= 0:
        raise ValueError(f"--player_imgsz muss > 0 sein, ist aber {args.player_imgsz}")
    if args.max_display_ids <= 0:
        raise ValueError(f"--max_display_ids muss > 0 sein, ist aber {args.max_display_ids}")
    if args.display_id_ttl <= 0:
        raise ValueError(f"--display_id_ttl muss > 0 sein, ist aber {args.display_id_ttl}")
    if args.pip_scale <= 0:
        raise ValueError(f"--pip_scale muss > 0 sein, ist aber {args.pip_scale}")
    if args.pip_margin < 0:
        raise ValueError(f"--pip_margin muss >= 0 sein, ist aber {args.pip_margin}")
    if not 0.0 <= args.pip_alpha <= 1.0:
        raise ValueError(f"--pip_alpha muss zwischen 0.0 und 1.0 liegen, ist aber {args.pip_alpha}")

    model = YOLO(str(model_path))

    player_model = None
    if not args.no_player_detection:
        player_model_path = Path(args.player_model_path)
        if player_model_path.exists():
            player_model = YOLO(str(player_model_path))
            print(f"Spieler-Modell geladen: {player_model_path}")
        else:
            print(
                f"Warnung: Spieler-Modell nicht gefunden ({player_model_path}), wird uebersprungen."
            )

    summary = process_video(
        model=model,
        input_path=input_path,
        output_path=output_path,
        conf_thresh=args.conf,
        min_points=args.min_points,
        use_fallback=not args.no_fallback,
        topdown_width=args.topdown_width,
        topdown_height=args.topdown_height,
        render_mode=args.render_mode,
        pip_scale=args.pip_scale,
        pip_margin=args.pip_margin,
        pip_position=args.pip_position,
        pip_alpha=args.pip_alpha,
        player_model=player_model,
        player_conf=args.player_conf,
        player_tracking=not args.no_player_tracking,
        player_tracker_cfg=args.player_tracker,
        player_imgsz=args.player_imgsz,
        max_display_ids=max(1, args.max_display_ids),
        display_id_ttl=max(1, args.display_id_ttl),
        show_pip_keypoints=not args.hide_pip_keypoints,
        show_video_keypoints=args.show_video_keypoints,
        show_zones=args.show_zones,
        log_path=log_path,
    )

    print("Verarbeitung abgeschlossen:")
    print(f"  Frames gesamt:        {summary['frames_total']}")
    print(f"  Neue Homographien:    {summary['frames_with_new_h']}")
    print(f"  Fallback-Homographien:{summary['frames_with_fallback_h']}")
    print(f"  Ohne Homographie:     {summary['frames_without_h']}")
    print(f"  Ausgabevideo:         {summary['output']}")
    if summary["log"]:
        print(f"  Logdatei:             {summary['log']}")


if __name__ == "__main__":
    main()

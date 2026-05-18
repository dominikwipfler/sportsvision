"""
Inferenz auf einem einzelnen Bild mit YOLO26-Pose Handball Court Detection.
"""

import argparse
import os

import cv2
import numpy as np
from ultralytics import YOLO

NUM_KEYPOINTS = 24

# Keypoint-Namen für Visualisierung
KP_NAMES = [
    "L-Ecke-R",
    "L-6m-R",
    "L-Tor-R",
    "L-Tor-L",
    "L-6m-L",
    "L-Ecke-L",
    "L-9m-R",
    "L-9m-L",
    "L-4m",
    "L-7m-R",
    "L-7m-L",
    "Mitte-O",
    "Mitte-U",
    "R-Ecke-L",
    "R-6m-L",
    "R-Tor-L",
    "R-Tor-R",
    "R-6m-R",
    "R-Ecke-R",
    "R-9m-L",
    "R-9m-R",
    "R-4m",
    "R-7m-L",
    "R-7m-R",
]

# Farben: Links=Blau, Mitte=Grün, Rechts=Rot
KP_COLORS = (
    [(255, 100, 0)] * 11  # Links (Blau)
    + [(0, 200, 0)] * 2  # Mitte (Grün)
    + [(0, 0, 255)] * 11  # Rechts (Rot)
)


def predict_keypoints(model, image_bgr, conf_thresh=0.25):
    """Gibt 24 Keypoints als Liste von (x, y) oder None zurück."""
    results = model(image_bgr, verbose=False)

    points = [None] * NUM_KEYPOINTS

    if not results or len(results[0].keypoints) == 0:
        return points, None

    # Bestes Ergebnis (höchste Konfidenz) verwenden
    result = results[0]

    if result.boxes is not None and len(result.boxes) > 0:
        confs = result.boxes.conf.cpu().numpy()
        best_idx = int(np.argmax(confs))

        if confs[best_idx] < conf_thresh:
            return points, confs[best_idx]

        kpts = result.keypoints[best_idx]
        kpt_data = kpts.data.cpu().numpy()[0] if kpts.data.dim() == 3 else kpts.data.cpu().numpy()

        for i in range(min(NUM_KEYPOINTS, len(kpt_data))):
            x, y = float(kpt_data[i][0]), float(kpt_data[i][1])
            vis = float(kpt_data[i][2]) if kpt_data.shape[-1] >= 3 else 1.0

            if vis > 0.5 and x > 0 and y > 0:
                points[i] = (x, y)

        return points, float(confs[best_idx])

    return points, None


def draw_keypoints(image_bgr, points, draw_indices=True, draw_names=False):
    """Zeichnet Keypoints auf das Bild."""
    out = image_bgr.copy()

    for idx, pt in enumerate(points):
        if pt is None or pt[0] is None or pt[1] is None:
            continue
        x, y = int(pt[0]), int(pt[1])
        color = KP_COLORS[idx]
        cv2.circle(out, (x, y), radius=6, color=color, thickness=-1)
        cv2.circle(out, (x, y), radius=7, color=(255, 255, 255), thickness=1)

        if draw_indices:
            cv2.putText(
                out,
                str(idx),
                (x + 8, y - 8),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )
        if draw_names and idx < len(KP_NAMES):
            cv2.putText(
                out,
                KP_NAMES[idx],
                (x + 8, y + 16),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.35,
                color,
                1,
                cv2.LINE_AA,
            )

    return out


def main():
    parser = argparse.ArgumentParser(description="YOLO26-Pose Inferenz auf Bild")
    parser.add_argument(
        "--model_path", required=True, type=str, help="Pfad zum trainierten Modell (best.pt)"
    )
    parser.add_argument("--input_path", required=True, type=str, help="Pfad zum Eingabebild")
    parser.add_argument("--output_path", required=True, type=str, help="Pfad zum Ausgabebild")
    parser.add_argument("--conf", type=float, default=0.25, help="Konfidenz-Schwelle")
    parser.add_argument(
        "--draw_indices", action="store_true", default=True, help="Keypoint-Indizes anzeigen"
    )
    parser.add_argument("--draw_names", action="store_true", help="Keypoint-Namen anzeigen")
    args = parser.parse_args()

    if not os.path.exists(args.model_path):
        raise FileNotFoundError(f"Modell nicht gefunden: {args.model_path}")
    if not os.path.exists(args.input_path):
        raise FileNotFoundError(f"Bild nicht gefunden: {args.input_path}")
    if not 0.0 <= args.conf <= 1.0:
        raise ValueError(f"--conf muss zwischen 0.0 und 1.0 liegen, ist aber {args.conf}")

    model = YOLO(args.model_path)
    image = cv2.imread(args.input_path)
    if image is None:
        raise ValueError(f"Bild konnte nicht gelesen werden: {args.input_path}")

    points, conf = predict_keypoints(model, image, conf_thresh=args.conf)
    rendered = draw_keypoints(
        image, points, draw_indices=args.draw_indices, draw_names=args.draw_names
    )

    out_dir = os.path.dirname(args.output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    cv2.imwrite(args.output_path, rendered)

    visible = sum(1 for p in points if p is not None)
    print(f"Gespeichert: {args.output_path}")
    print(
        f"Keypoints: {visible}/{NUM_KEYPOINTS}, Konfidenz: {conf:.3f}"
        if conf
        else f"Keypoints: {visible}/{NUM_KEYPOINTS}, kein Court erkannt"
    )


if __name__ == "__main__":
    main()

"""
Homographie-Schätzung für Handball-Court-Keypoints.

Konvertiert erkannte Bild-Keypoints in eine Homographie-Matrix,
die Bildkoordinaten auf Weltkoordinaten (Feldebene) abbildet.
"""

import cv2
import numpy as np


def collect_correspondences(predicted_points, court_reference):
    """Sammelt korrespondierende Bild- und Referenzpunkte aus den Inputs."""
    src_points = []
    dst_points = []

    for i in range(len(predicted_points)):
        point = predicted_points[i]
        if point is None:
            continue
        if i not in court_reference:
            continue
        src_points.append(point)
        dst_points.append(court_reference[i])

    return np.array(src_points, dtype=np.float32), np.array(dst_points, dtype=np.float32)


def _reprojection_errors(h_matrix, src_points, dst_points):
    """Berechnet Reprojektionfehler in Zielkoordinaten (z. B. Meter)."""
    if h_matrix is None or len(src_points) == 0:
        return np.array([], dtype=np.float32)

    projected = cv2.perspectiveTransform(src_points.reshape(-1, 1, 2), h_matrix).reshape(-1, 2)
    errors = np.linalg.norm(projected - dst_points, axis=1)
    return errors.astype(np.float32)


def estimate_homography(
    predicted_points,
    court_reference,
    return_details=False,
    method=cv2.RANSAC,
    ransac_reproj_threshold=3.0,
):
    """
    Schätzt die Homographie-Matrix aus erkannten Keypoints.

    Die Homographie-Matrix H bildet Bildkoordinaten auf Weltkoordinaten ab:

        world_point = H @ image_point

    Args:
        predicted_points: Liste mit Länge 24 (Index 0..23).
            Jedes Element ist entweder:
            - (x, y): Pixelkoordinate im Bild (float oder int)
            - None: Punkt wurde nicht erkannt

        court_reference: Dict mit Länge 24 (Index 0..23).
            {index: (X, Y)} mit Feldkoordinaten in Metern.

    Returns:
        Standard (return_details=False):
            H: Homographie-Matrix (3x3 numpy array) bei Erfolg, sonst None.
        Erweiterter Modus (return_details=True):
            Dict mit H, mask, inlier_count, inlier_ratio, num_points,
            mean_reprojection_error, median_reprojection_error.

    Validierung & Filtern:
        - Nur Punktpaare mit predicted_points[i] != None werden verwendet.
        - Minimum 4 korrespondierende Punkte erforderlich.

    Homographie-Berechnung:
        - Verwendet cv2.findHomography() mit RANSAC.
        - RANSAC macht die Schätzung robust gegen fehlerhafte Keypoints.
    """

    src_points, dst_points = collect_correspondences(predicted_points, court_reference)

    details = {
        "H": None,
        "mask": None,
        "num_points": int(len(src_points)),
        "inlier_count": 0,
        "inlier_ratio": 0.0,
        "mean_reprojection_error": None,
        "median_reprojection_error": None,
    }

    # Schritt 1: Minimum-Anzahl prüfen
    if len(src_points) < 4:
        return details if return_details else None

    # Schritt 2: Homographie berechnen
    try:
        h_matrix, mask = cv2.findHomography(
            src_points,
            dst_points,
            method=method,
            ransacReprojThreshold=ransac_reproj_threshold,
        )
    except Exception:
        return details if return_details else None

    if h_matrix is None:
        return details if return_details else None

    details["H"] = h_matrix
    details["mask"] = mask

    if mask is not None and len(mask) == len(src_points):
        mask_flat = mask.astype(bool).reshape(-1)
        inlier_count = int(np.sum(mask_flat))
        details["inlier_count"] = inlier_count
        details["inlier_ratio"] = inlier_count / float(len(src_points)) if len(src_points) else 0.0

        inlier_src = src_points[mask_flat]
        inlier_dst = dst_points[mask_flat]
        errors = _reprojection_errors(h_matrix, inlier_src, inlier_dst)
    else:
        errors = _reprojection_errors(h_matrix, src_points, dst_points)

    if len(errors) > 0:
        details["mean_reprojection_error"] = float(np.mean(errors))
        details["median_reprojection_error"] = float(np.median(errors))

    return details if return_details else h_matrix

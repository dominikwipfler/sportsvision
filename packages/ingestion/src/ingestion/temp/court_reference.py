"""Referenzkoordinaten des Handballfelds fuer Homographie-Berechnungen.

Das Koordinatensystem liegt auf der Spielflaeche:
  - x: Feldlaenge in Metern, von links nach rechts (0 -> 40)
  - y: Feldbreite in Metern, von oben nach unten (0 -> 20)

Die Reihenfolge der Punkte muss exakt zu den YOLO-Keypoint-Indizes passen.
"""

# Index-Reihenfolge gemaess experiments/yolo26_pose/handball_court_combined_full.yaml
COURT_REFERENCE = {
    0: (0.0, 0.0),  # links_ecke_rechts -> obere linke Ecke
    1: (0.0, 2.5),  # links_6m_rechts
    2: (0.0, 8.5),  # links_tor_rechts
    3: (0.0, 11.5),  # links_tor_links
    4: (0.0, 17.5),  # links_6m_links
    5: (0.0, 20.0),  # links_ecke_links -> untere linke Ecke
    6: (3.0, 0.0),  # links_9m_rechts
    7: (3.0, 20.0),  # links_9m_links
    8: (4.0, 10.0),  # links_4m
    9: (7.0, 9.5),  # links_7m_rechts
    10: (7.0, 10.5),  # links_7m_links
    11: (20.0, 0.0),  # mitte_oben
    12: (20.0, 20.0),  # mitte_unten
    13: (40.0, 0.0),  # rechts_ecke_links -> obere rechte Ecke
    14: (40.0, 2.5),  # rechts_6m_links
    15: (40.0, 8.5),  # rechts_tor_links
    16: (40.0, 11.5),  # rechts_tor_rechts
    17: (40.0, 17.5),  # rechts_6m_rechts
    18: (40.0, 20.0),  # rechts_ecke_rechts -> untere rechte Ecke
    19: (37.0, 0.0),  # rechts_9m_links
    20: (37.0, 20.0),  # rechts_9m_rechts
    21: (36.0, 10.0),  # rechts_4m
    22: (33.0, 9.5),  # rechts_7m_links
    23: (33.0, 10.5),  # rechts_7m_rechts
}


COURT_REFERENCE_NAMES = {
    0: "links_ecke_rechts",
    1: "links_6m_rechts",
    2: "links_tor_rechts",
    3: "links_tor_links",
    4: "links_6m_links",
    5: "links_ecke_links",
    6: "links_9m_rechts",
    7: "links_9m_links",
    8: "links_4m",
    9: "links_7m_rechts",
    10: "links_7m_links",
    11: "mitte_oben",
    12: "mitte_unten",
    13: "rechts_ecke_links",
    14: "rechts_6m_links",
    15: "rechts_tor_links",
    16: "rechts_tor_rechts",
    17: "rechts_6m_rechts",
    18: "rechts_ecke_rechts",
    19: "rechts_9m_links",
    20: "rechts_9m_rechts",
    21: "rechts_4m",
    22: "rechts_7m_links",
    23: "rechts_7m_rechts",
}


COURT_MAPPING = {
    "links-ecke-rechts": 0,
    "links-6m-rechts": 1,
    "links-tor-rechts": 2,
    "links-tor-links": 3,
    "links-6m-links": 4,
    "links-ecke-links": 5,
    "links-9m-rechts": 6,
    "links-9m-links": 7,
    "links-4m": 8,
    "links-7m-rechts": 9,
    "links-7m-links": 10,
    "mitte-oben": 11,
    "mitte-unten": 12,
    "rechts-ecke-links": 13,
    "rechts-6m-links": 14,
    "rechts-tor-links": 15,
    "rechts-tor-rechts": 16,
    "rechts-6m-rechts": 17,
    "rechts-ecke-rechts": 18,
    "rechts-9m-links": 19,
    "rechts-9m-rechts": 20,
    "rechts-4m": 21,
    "rechts-7m-links": 22,
    "rechts-7m-rechts": 23,
}

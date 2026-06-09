# Contrastive Formation Encoder — Vollständige Anleitung

Dieses Dokument beschreibt das gesamte Contrastive-Learning-System für die Formations-Erkennung im WELS-Projekt, warum es existiert, wie es funktioniert und wie es genutzt wird.

---

## Warum Contrastive Learning?

Die Homographie-Pipeline (Schritt in `wels-ingest`) projiziert Spielerpositionen von Pixel-Koordinaten in Feld-Koordinaten (`court_x`, `court_y`). Dieser Schritt ist fehleranfällig:

| Fehlerquelle | Auswirkung |
|---|---|
| Bounding Box nicht perfekt gesetzt | Fußpunkt des Spielers um 20–50 cm verschoben |
| Homographie-Schätzung aus wenigen Keypoints | Skalierungsfehler bis ±5% |
| Kamera nicht exakt kalibriert | Leichte Rotation des gesamten Feldes |
| Spieler kurz verdeckt / nicht erkannt | Fehlende Position in der Formation |
| Tracking-ID-Wechsel | Ausreißer-Position für einen Frame |

Die **regelbasierte Formationserkennung** (`analysis/formation.py`) arbeitet mit festen Schwellenwerten auf `court_x`/`court_y` — ein einzelner Ausreißer-Spieler kann die Formation von `6-0` auf `unknown` kippen.

Das **Contrastive-Learning-System** löst das, indem der Encoder lernt: *zwei verrauschte Ansichten derselben Formation sollen im Embedding-Raum nah beieinander liegen.* Dadurch wird die Klassifikation robust gegenüber allen oben genannten Fehlern.

---

## Architektur-Übersicht

```
Video (MP4)
    │
    ▼
wels-ingest                          ← CV-Pipeline: YOLO + Homographie
    │  schreibt nach DuckDB:
    │  players (court_x, court_y, pixel_foot_x/y, confidence, on_court, ...)
    │
    ▼
wels-formation-train                 ← Self-supervised, kein Labeling nötig!
    │  liest: players-Tabelle
    │  trainiert: SimCLR Formation Encoder
    │  speichert: data/input/models/formation_encoder.pt
    │
    ▼
wels-score <match_id>                ← Batch-Scoring
    │  liest: players, frames, ball
    │  schreibt:
    │    formations              (Label pro Team pro Frame)
    │    formation_embeddings    (128-dim Vektor + Label, für Visualisierung)
    │    action_predictions      (nur wenn action_predictor.pt vorhanden)
    │    possession_phases       (aus has_ball-Spalte)
    │
    ▼
Backend API → Frontend Dashboard
```

---

## Technische Details

### Modell: SimCLR Formation Encoder (`models/formation_encoder.py`)

**Architektur: DeepSets** — permutationsinvariant (Spielerreihenfolge egal)

```
Input:  (B, 7, 2)    — Batch × max. 7 Spieler × (x, y), nullgepaddet
          │
     _PlayerMLP      2 → 32 → 64   pro Spieler, unabhängig
          │
   masked mean pool                 ignoriert Padding-Einträge
          │
   Formation MLP     64 → 128       globale Formation-Repräsentation
          │
  Encoder Output:   (B, 128)        ← wird nach dem Training genutzt
          │
  Proj. Head MLP    128 → 64        ← nur während Training, danach verworfen
          │
  L2-normalisiert:  (B, 64)         ← NT-Xent Loss
```

### Training: SimCLR (`training/contrastive_formation.py`)

Für jede Formation werden **zwei augmentierte Ansichten** erzeugt. Das Modell lernt, diese als "gleich" zu erkennen, während es alle anderen Formationen im Batch als "verschieden" behandelt.

**Augmentierungen (simulieren echte Pipeline-Fehler):**

| Augmentierung | Parameter | Simulierter Fehler |
|---|---|---|
| `_jitter()` | σ = 2.5% des Feldes ≈ 1m | Bounding Box falsch gesetzt |
| `_scale()` | ±5% uniform | Homographie Skalierungsfehler |
| `_rotate()` | ±3° um Schwerpunkt | Kamera-/Kalibrierungsfehler |
| `_dropout()` | 1 zufälliger Spieler entfernt | Spieler nicht erkannt |
| `_outlier()` | 1 Spieler an zufällige Position | Track-ID-Wechsel / falsches Bbox |
| Permutation | zufällig | DeepSets-Invarianz sicherstellen |

**Loss: NT-Xent (Normalized Temperature-scaled Cross-Entropy)**
```
L = -log( exp(sim(z_i, z_j) / τ) / Σ_k exp(sim(z_i, z_k) / τ) )
```
Temperatur `τ = 0.5`, Adam-Optimizer, lr = 3e-4, CosineAnnealingLR.

### Inferenz: k-NN über synthetische Referenzen (`analysis/formation_contrastive.py`)

Nach dem Training wird **kein Labeling benötigt**. Die Klassifikation funktioniert durch:

1. Synthetische kanonische Formationen (50 Beispiele pro Klasse) in den Embedding-Raum projizieren
2. Neue Formation einbetten → k-NN (k=5) über Cosinus-Ähnlichkeit → Majority Vote

**Formation-Labels:**

| Label | Bedeutung |
|---|---|
| `6-0` | 6 Verteidiger in kompakter horizontaler Linie |
| `5-1` | 5 in Linie + 1 Presser vorne |
| `4-2` | 4 hinten + 2 in der Mitte |
| `attack` | Team im gegnerischen Halbfeld |
| `transition` | Spieler über das gesamte Feld verteilt |
| `unknown` | Weniger als 4 gültige Spieler-Positionen |

---

## Schritt-für-Schritt Workflow

### Voraussetzungen

```
data/input/
├── models/
│   └── ingestion/
│       ├── player_detection.pt    ← Custom YOLO: Spieler-Klassen      (✓ vorhanden)
│       ├── ball_detection.pt      ← Custom YOLO: Handball              (✓ vorhanden)
│       └── court_detection.pt     ← YOLO-Pose: Feldmarkierungs-Keypoints  (fehlt → Fallback auf Pixel-Koordinaten)
└── botsort.yaml                   ← ByteTrack-Konfiguration            (✓ vorhanden)
```

> **Hinweis court_detection.pt:** Ohne dieses Modell werden `court_x`/`court_y` nicht befüllt.
> Die Pipeline läuft trotzdem durch und nutzt normalisierte Pixel-Koordinaten als Fallback.
> Formation-Training und Klassifikation funktionieren weiterhin, aber die Positionen sind
> in Pixel-Raum statt in Meter-Raum. Für beste Qualität sollte `court_detection.pt` nachgereicht werden.

Optional (verbessert Positions-Genauigkeit stark):
```
data/input/calibration/court.json    ← Feld-Kalibrierung (Keypoint-Mapping)
```

### Schritt 1: Video ingesten

```bash
cd packages/ingestion

# Mit GPU (empfohlen):
uv run wels-ingest <pfad/zum/video.mp4> <match_id>

# Ohne GPU (langsamer, aber funktioniert):
WELS_DEVICE=cpu uv run wels-ingest <pfad/zum/video.mp4> <match_id>

# Mit Feld-Kalibrierung (für genaue court_x/court_y):
WELS_DEVICE=cpu uv run wels-ingest <pfad/zum/video.mp4> <match_id> \
    --calibration data/input/calibration/court.json
```

**Beispiele für diese Matches:**
```bash
# Kurzes Testvideo (2 Minuten)
WELS_DEVICE=cpu uv run wels-ingest \
    "C:/Users/domwipfler/Downloads/testvideo2min.mp4" testvideo2min

# Langes Match (empfohlen für besseres Training):
WELS_DEVICE=cpu uv run wels-ingest \
    "C:/Users/domwipfler/Downloads/sl_1284648_2025-10-05_1284648_tvb_stuttgart-mt_melsungen_1080p30_6499kbps.mp4" \
    stuttgart_melsungen_2025

WELS_DEVICE=cpu uv run wels-ingest \
    "C:/Users/domwipfler/Downloads/2026-05-07_1284764_Stuttgart_Loewen.mp4" \
    stuttgart_loewen_2026

WELS_DEVICE=cpu uv run wels-ingest \
    "C:/Users/domwipfler/Downloads/2026-03-29_1284719_Stuttgart_Lemgo.mp4" \
    stuttgart_lemgo_2026
```

**Wie lange dauert das?**
- GPU (RTX 3080+): ca. 1–2 min pro Spielminute
- CPU: ca. 5–10 min pro Spielminute
- Für 1h-Videos auf CPU: ~5–10 Stunden — am besten über Nacht laufen lassen

### Schritt 2: Formation Encoder trainieren

```bash
cd packages/ml

# Auf allen vorhandenen Match-Daten trainieren (empfohlen):
uv run wels-formation-train

# Nur auf einem Match trainieren:
uv run wels-formation-train --match-id testvideo2min

# Mit mehr Epochen für bessere Qualität:
uv run wels-formation-train --epochs 300 --batch-size 128

# Auf CPU (kein GPU nötig, läuft schnell):
WELS_DEVICE=cpu uv run wels-formation-train --epochs 200
```

**Was passiert intern:**
1. Alle Spielerpositionen aus DuckDB laden (`on_court=TRUE`)
2. Normalisieren auf [0,1], Centroid subtrahieren, auf 7 Spieler padden
3. SimCLR-Training: pro Epoche werden augmentierte Paare gebildet und NT-Xent Loss minimiert
4. Checkpoint wird gespeichert nach: `data/input/models/formation_encoder.pt`

**Wie lange dauert das?**
- CPU, 200 Epochen, ~5000 Samples: ca. 5–15 Minuten
- Mehr Daten (3 lange Matches) = besser, dauert proportional länger

**Benötigte Datenmenge:**
- Minimum: 1 kurzes Video (~200–500 Samples) — funktioniert, aber Qualität begrenzt
- Empfohlen: 2–3 lange Matches (~50.000+ Samples) — robuste Embeddings

### Schritt 3: Match neu scoren

```bash
cd packages/ml

# Einzelnes Match scoren:
WELS_DEVICE=cpu uv run wels-score testvideo2min

# Alle ingested Matches nacheinander neu scoren:
WELS_DEVICE=cpu uv run wels-score stuttgart_melsungen_2025
WELS_DEVICE=cpu uv run wels-score stuttgart_loewen_2026
WELS_DEVICE=cpu uv run wels-score stuttgart_lemgo_2026
```

Der Scorer erkennt `formation_encoder.pt` automatisch und verwendet den Contrastive-Classifier. Wenn die Datei nicht existiert, fällt er auf die regelbasierte Methode zurück.

**Was in DuckDB geschrieben wird:**

```sql
-- Formation-Label pro Team pro Frame (alle 5 Frames)
SELECT * FROM formations WHERE match_id = 'testvideo2min' LIMIT 10;

-- 128-dim Embedding (emb_0, emb_1 = erste 2 Dims für Scatter-Plots)
SELECT frame_id, team, formation, emb_0, emb_1
FROM formation_embeddings WHERE match_id = 'testvideo2min' LIMIT 10;
```

---

## Fallback-Verhalten

Das System ist so gebaut, dass es immer etwas produziert:

```
formation_encoder.pt vorhanden?
    JA  → ContrastiveFormationClassifier (k-NN, robust zu Rauschen)
    NEIN → regelbasierter Classifier (Schwellenwerte auf court_x/court_y)

court_x / court_y vorhanden? (Homographie erfolgreich)
    JA  → Koordinaten in Metern, normalisiert auf Feldgröße (40m × 20m)
    NEIN → Pixel-Koordinaten als Fallback, normalisiert auf 1920×1080
```

---

## Qualität verbessern: Mehrere Matches verwenden

Je mehr Matches eingespielt werden, desto besser lernt der Encoder die Varianz echter Handball-Formationen:

```bash
# Alle 3 langen Matches ingesten (am besten parallel auf mehreren Terminals):
WELS_DEVICE=cpu uv run wels-ingest ".../sl_1284648...mp4" stuttgart_melsungen_2025
WELS_DEVICE=cpu uv run wels-ingest ".../2026-05-07...mp4" stuttgart_loewen_2026
WELS_DEVICE=cpu uv run wels-ingest ".../2026-03-29...mp4" stuttgart_lemgo_2026

# Dann Encoder auf allen Daten trainieren:
uv run wels-formation-train --epochs 300

# Dann alle Matches neu scoren:
for match_id in stuttgart_melsungen_2025 stuttgart_loewen_2026 stuttgart_lemgo_2026; do
    uv run wels-score $match_id
done
```

---

## Relevante Dateien

| Datei | Beschreibung |
|---|---|
| `packages/ml/src/ml/models/formation_encoder.py` | SimCLR-Modell (DeepSets-Encoder + Projektionskopf) |
| `packages/ml/src/ml/training/contrastive_formation.py` | SimCLR-Trainingschleife mit Augmentierungen |
| `packages/ml/src/ml/analysis/formation_contrastive.py` | Inferenz: embed() + classify() via k-NN |
| `packages/ml/src/ml/data/formation_features.py` | DuckDB → FormationSample (Normalisierung, Padding) |
| `packages/ml/src/ml/scoring.py` | MatchScorer: ruft Contrastive- oder Regel-Classifier auf |
| `packages/ml/src/ml/storage/schema.py` | formations + formation_embeddings Tabellen-Schema |
| `packages/ml/src/ml/cli_formation.py` | wels-formation-train Entry Point |
| `packages/ml/src/ml/cli.py` | wels-score Entry Point |

---

## Häufige Probleme

**`No formation samples found`**
→ `wels-ingest` wurde noch nicht ausgeführt, oder alle `on_court`-Werte sind FALSE. Prüfen mit:
```sql
SELECT COUNT(*) FROM players WHERE on_court = TRUE;
```

**`formation_encoder.pt` wird ignoriert / nicht gefunden**
→ Datei muss in `data/input/models/formation_encoder.pt` liegen (relativ zum Repo-Root).

**Alle Formationen sind `unknown`**
→ Weniger als 4 Spieler pro Frame erkannt. Ursache: Detection-Confidence zu hoch oder Homographie-Fehler. `WELS_DETECTION_CONFIDENCE=0.2` versuchen.

**Training abbricht mit `CUDA out of memory`**
→ `WELS_DEVICE=cpu uv run wels-formation-train --batch-size 32`

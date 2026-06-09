# POC: Contrastive Learning für Handball-Formationserkennung

## Hintergrund

Die Homographie-Pipeline gibt für jeden Spieler pro Frame eine court-Position
`(court_x, court_y)` in Metern aus (x ∈ [0, 40], y ∈ [0, 20]).
Ziel dieses POC ist es zu prüfen, ob **Contrastive Learning** aus diesen
Koordinaten robuste Formationsrepräsentationen lernen kann – **ohne Labeldaten**.

---

## 1. Gewählte Architektur

### Warum SimCLR?

SimCLR ist der einfachste und am besten verstandene Contrastive-Learning-Ansatz.
Er braucht keine Labeldaten, keine Memory Bank und keine Momentum-Encoder
(wie MoCo). Für einen POC ist das ideal: minimale Komplexität, maximale
Interpretierbarkeit.

### Warum DeepSets-Encoder?

Handball-Formationen haben **keine natürliche Reihenfolge** der Spieler.
Ein Standard-MLP würde denselben Input anders enkodieren, wenn Spieler 3 und 4
die Plätze tauschen – obwohl die Formation identisch ist.

**DeepSets** löst das:
1. Jeder Spieler wird mit demselben kleinen MLP unabhängig enkodiert
2. Die Ergebnisse werden per **masked mean pooling** aggregiert
3. Ein weiteres MLP erzeugt das finale Formations-Embedding

Das ist **permutation-invariant** by design.

```
Input (B, N, 2)
     │
     ├─ PlayerMLP (geteilt) → (B, N, 64)
     │   Linear(2→32) → LayerNorm → ReLU → Linear(32→64) → ReLU
     │
     ├─ Masked Mean Pool → (B, 64)
     │   (Padding-Einträge bei (0,0) werden ignoriert)
     │
     └─ FormationMLP → (B, 128)
         Linear(64→128) → LayerNorm → ReLU → Linear(128→128)
              │
              └─ ProjectionHead → (B, 64) → L2-Norm
                  Linear(128→128) → ReLU → Linear(128→64)
```

**Parameter:** ~40.000 – absichtlich klein für schnelles Training.

---

## 2. Augmentierungen

Augmentierungen sind das Herzstück von Contrastive Learning:
Sie definieren, **was das Modell als "gleich" lernen soll**.

Zwei augmentierte Versionen desselben Frames sind ein **positives Paar** –
das Modell soll ihre Embeddings einander annähern. Alle anderen Paare im
Batch sind negativ.

| Augmentierung | Parameter | Zweck |
|---|---|---|
| **Position Jitter** | σ = 0.5m | Simuliert Detektionsungenauigkeit (±halbe Körperbreite) |
| **Globaler Shift** | p=0.7, σ=1m | Formation verschiebt sich leicht (Ballbewegung, Kameradrift) |
| **Spieler-Dropout** | p=0.5, 1 Spieler | Okklusionen → nicht jeder Spieler wird erkannt |
| **Y-Flip** | p=0.3 | Formation ist zur Längsmittellinie symmetrisch |
| **Permutation** | immer | Bestätigt Permutationsinvarianz auch auf Datenebene |

**Was das Modell damit lernt:**
Die Repräsentation soll **invariant** gegenüber kleinen Positionsfehlern,
fehlenden Spielern und Spiegelungen sein – aber **sensitiv** gegenüber
dem grundlegenden Formations-Muster (alle vorne vs. kompakte Linie etc.).

---

## 3. NT-Xent Loss

Der **Normalized Temperature-scaled Cross Entropy Loss** ist der SimCLR-Loss.

Für einen Batch der Größe B:
- Zwei Augmentierungen erzeugen 2B Projektionen z₁, …, z_B und z'₁, …, z'_B
- (z_i, z'_i) ist ein **positives Paar**
- Alle 2(B−1) anderen Kombinationen sind **negativ**

```
L = − (1/2B) Σᵢ [ log exp(sim(zᵢ, z'ᵢ)/τ) / Σⱼ≠ᵢ exp(sim(zᵢ, zⱼ)/τ) ]
```

- `sim(u, v)` = Cosine-Ähnlichkeit (da L2-normalisiert = Skalarprodukt)
- `τ` = Temperatur (0.5) – niedrig → scharfe Kontraste, hoch → weichere Verteilung

**In der Implementierung:** Beide Richtungen werden in einem einzigen
`cross_entropy()`-Aufruf berechnet (2B × 2B Ähnlichkeitsmatrix).

---

## 4. Synthetische Daten

Da die Pipeline bisher keine Kalibrierungsdateien nutzte, sind `court_x`/`court_y`
in der DuckDB noch NULL. Für den POC werden realistische Formationsdaten
synthetisch generiert:

| Formation | Beschreibung | Merkmal |
|---|---|---|
| **6-0 Abwehr** | 6 Spieler in kompakter Linie auf Höhe 8–12m | Kleiner x-Spread, gleichmäßiger y-Spread |
| **5-1 Abwehr** | 5 in Linie + 1 Presser 3–6m davor | Bimodaler x-Spread |
| **4-2 Abwehr** | 4 hinten + 2 davor | Zwei x-Cluster |
| **Angriff** | Alle Spieler in der gegnerischen Hälfte (x > 20m) | Hohe x-Werte |
| **Umschaltspiel** | Spieler über gesamtes Feld verteilt | Großer x-Spread, kein Cluster |

**Umschalten auf echte Daten:**
```python
X, frame_ids = load_real_data("data/output/duckdb/matches.duckdb", match_id="5a61b4c5")
dataset = FormationDataset(X, np.zeros(len(X), dtype=int))  # Labels unbekannt
```

---

## 5. Visualisierung interpretieren

Das Skript erzeugt drei Panels:

### Panel 1: Trainings-Verlauf
- Der NT-Xent Loss sollte **monoton fallen**
- Startwert ~log(2B) ≈ log(128) ≈ 4.8 (Raten auf gut Glück)
- Wenn der Loss nicht fällt: Augmentierungen zu stark oder Batch zu klein

### Panel 2: t-SNE der Embeddings
- **Jeder Punkt** = eine Formation (500 pro Klasse)
- **Farbe** = Formationstyp (bekannt weil synthetisch, im echten Fall unbekannt)
- **Gut:** klar getrennte Cluster ohne explizite Labels → Modell hat
  Formations-Struktur gelernt
- **Schlecht:** alles vermischt → Augmentierungen zu stark, oder die Formationen
  sind intrinsisch schwer zu trennen

### Panel 3: Beispiel-Formationen
- Zeigt je 1 Sample pro Formationstyp auf dem Spielfeld
- Graue Vertikallinien: 6m- und 9m-Linie (typische Abwehrzonen)
- Zum visuellen Abgleich mit den t-SNE-Clustern

---

## 6. Nächste Schritte

1. **Echte court-Koordinaten:** Kalibrierungsfile mitgeben beim nächsten
   `wels-ingest`-Lauf → `court_x`/`court_y` werden befüllt

2. **Feintuning mit Pseudo-Labels:** t-SNE-Cluster manuell labeln →
   wenige Labels + großer unlabeled Pool → Semi-Supervised Fine-Tuning

3. **Zeitliche Komponente:** Formationswechsel in Zeitfenstern modellieren
   (z.B. 10 aufeinanderfolgende Frames als Sequenz → LSTM auf den Embeddings)

4. **Integration in den bestehenden Classifier:** Die gelernten Embeddings
   als Feature-Vektor für den Threshold-Classifier in `formation.py` nutzen
   oder als Ersatz (k-NN Clustering)

5. **Evaluation:** Wenn Labels vorhanden → Linear Probing (einfrieren des
   Encoders, nur linearer Klassifier trainiert) als Standard-Benchmark für
   Repräsentationsqualität

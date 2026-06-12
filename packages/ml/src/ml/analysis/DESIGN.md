# Spielzugerkennung — Design (HWCP-153/154/155)

Regelbasierte Erkennung von Handball-Spielzügen aus den Top-View-Koordinaten
der Homographie-Pipeline (`players.court_x/court_y`, Feld 40×20 m, Tore bei
x=0 und x=40, Mittellinie x=20).

## Datenrealität (bestimmt das Design)

Analyse der `matches.duckdb` (Juni 2026):

| Eigenschaft | Befund | Konsequenz |
|---|---|---|
| Track-IDs | ~1000 Tracks für 14 Spieler in 2 min; Tracks reißen nach Sekunden ab | keine stabilen Identitäten → nur kurze, lokale Muster aus 1–2 Fragmenten erkennbar |
| Team-Labels | pro Frame vergeben, flackern innerhalb eines Tracks | Mehrheitsentscheid pro Segment |
| `velocity_x/y` | praktisch unbefüllt (≈0) | Geschwindigkeiten aus geglätteten Positionen ableiten |
| `has_ball` | nur bei manchen Matches gesetzt | Angriffsrichtung/-team heuristisch aus Positionsclustern |
| Framerate | 30 fps (`testvideo2min`) bis Stride 2 (~15 fps, `stuttgart_loewen_2026`) | alle Schwellwerte zeitbasiert (s, m, m/s), nie framebasiert |
| `matches`-Tabelle | die besten Datensätze sind Waisen (kein `matches`-Eintrag) | `wels-plays`-CLI mit fps-Fallback aus `frames.timestamp_s` |

## Warum regelbasiert und nicht DTW (HWCP-155 AK)

Der frühere DTW-Ansatz (CV-POC) wird **begründet verworfen**:

1. DTW aligniert vollständige Trajektorien gegen Referenz-Templates. Die
   Daten liefern aber nur Sekunden-Fragmente ohne Rollenzuordnung — es gibt
   nichts Stabiles zu alignieren.
2. Es existieren keine gelabelten Referenz-Spielzüge, aus denen Templates
   gebaut werden könnten.
3. Geometrische Prädikate (Abstände, Geschwindigkeiten, Zonen) sind für
   Trainer erklärbar („zwei Spieler kreuzen mit ≥1,2 m/s im Rückraum") und
   pro Spielzug einzeln justierbar.

DTW bleibt eine Option als *Verfeinerung* auf bereits erkannten, validierten
Eventfenstern (z. B. zur Unterscheidung Kreuzen vs. Parallelstoß).

## Erkannte Spielzüge (HWCP-154)

Alle Schwellwerte stehen als Konstanten am Kopf von `plays.py`.

### 1. Kreuzen (`kreuzen`)
Zwei Track-Fragmente desselben angreifenden Teams tauschen ihre laterale
(y-)Reihenfolge: beide laufen (≥1,2 m/s) mit entgegengesetzter y-Richtung,
passieren einander in ≤2,5 m Abstand, beide im Rückraum-Band 4,5–16 m vor dem
angegriffenen Tor. Eventfenster: Kreuzungszeitpunkt ±1,5 s.

### 2. Einläufer (`einlaeufer`)
Ein Fragment des angreifenden Teams verringert seinen Torabstand innerhalb
≤5 s überwiegend monoton (≥70 % fallende Schritte) von >9,5 m auf <7,5 m
(Netto-Annäherung ≥3 m) und bleibt danach ≥1 s in Kreisnähe (<8,5 m).
Startabstand ≤16 m verhindert, dass ein Gegenstoß-Sprint als Einläufer zählt.

### 3. Tempogegenstoß (`tempogegenstoss`)
Der Mannschafts-Schwerpunkt (≥3 gemappte Spieler) bewegt sich anhaltend mit
≥2 m/s Richtung gegnerisches Tor, Netto-Verschiebung ≥12 m in ≤10 s, Start in
der eigenen Hälfte, Ende klar jenseits der Mittellinie. Arbeitet auf
Schwerpunkten statt Einzeltracks → immun gegen Track-Fragmentierung.

**Nicht gewählt:** Sperren/Absetzen (braucht Körperkontakt-Information),
Jugo/Überzieher (lange Kombinationen, brauchen stabile Identitäten und
Ballverfolgung), Kempa (Ball-Flugbahn nötig).

## Angriffskontext-Heuristik

`infer_attack_contexts()` bestimmt pro 1-s-Bin, welches Tor angegriffen wird
und von wem — ohne `has_ball`:

- Beim Positionsangriff stehen *beide* Teams nahe einem Tor (Median-x aller
  Spieler <14 m bzw. >26 m).
- Die Abwehr steht kompakt am 6-m-Raum, der Angriff weiter draußen → das Team
  mit dem **größeren** mittleren Torabstand greift an (Margin ≥1 m).
- In Übergangsphasen gibt es keinen Kontext; Kreuzen nutzt dann einen lokalen
  Fallback (nächstes Tor + ≥2 Verteidiger zwischen Kreuzern und Tor),
  Einläufer wird ohne Kontext nicht gemeldet (zu hohe Verwechslungsgefahr).

## Architektur & Datenfluss

```
players (DuckDB) ──SQL (scoring.py / cli_plays.py)──▶ rows-Dicts
    ──▶ ml.analysis.plays.detect_plays()   (pure: Segmente → Kontexte → 3 Detektoren → Merge)
    ──▶ play_events (DuckDB)
    ──▶ backend GET /api/v1/matches/{id}/plays, /play-summary
    ──▶ Frontend-Tab „Angriff“ (Karten → Szenenliste → Videoplayer + Mini-Feld)
```

- `ml/analysis/plays.py` — pure functions, testbar ohne DB/GPU
  (`tests/test_plays.py`, synthetische Trajektorien).
- `ml/storage/schema.py` — Tabelle `play_events`; `details` enthält
  herunter­gesampelte Trajektorien (`[[t,x,y],…]`) für die Feldvisualisierung
  im Frontend (Schwerpunkt-Pfad mit `track_id = -1`).
- `ml/scoring.py` — Schritt 4 des `MatchScorer` (einziger DB-Schreiber).
- `ml/cli_plays.py` (`wels-plays <match_id>`) — Spielzugerkennung einzeln
  ausführen; toleriert fehlende `matches`-Einträge.
- Duplikate durch Track-Brüche (derselbe reale Spielzug unter mehreren
  Track-Paaren) werden zeitlich gemerged (`merge_events`, Gap ≤1 s).

## Validierung (HWCP-156)

Vorgehen: `wels-plays testvideo2min` und `wels-plays stuttgart_loewen_2026`
ausführen, Events im Frontend-Tab „Angriff“ gegen die Videoszene prüfen.
Ergebnisse (True/False-Positives pro Typ, Schwellwert-Empfehlungen) hier
ergänzen.

### Erste Ergebnisse (automatischer Lauf, 2026-06-12 — manuelle Video-Prüfung ausstehend)

- `testvideo2min` (2:14 min, 30 fps): **11 Events** — 5 Kreuzen, 5 Einläufer,
  1 Tempogegenstoß. Plausible Dichte (~5 Events/min im Positionsangriff).
- `stuttgart_loewen_2026` (7:09 min, Stride 2): **23 Events** — 10 Kreuzen,
  9 Einläufer, 4 Tempogegenstöße. Detektoren funktionieren also auch bei
  halbierter Framerate.

Beobachtungen aus der Entwicklung (bereits behoben):

1. *Doppelter Tempogegenstoß:* Beim Konter sprinten beide Teams — der
   Schwerpunkt allein unterscheidet Konter nicht von Rückzug. Fix: Das Team
   muss im Angriffskontext kurz nach dem Lauf (≤4 s) das angreifende Team am
   Ziel-Tor sein (`_is_attacking_after`).
2. *Centroid-Sprünge:* Wechselnde Track-Besetzung (Spieler betreten/verlassen
   das Bild) ließ den Schwerpunkt >8 m/s „springen“ → 1-s-Phantom-Gegenstöße.
   Fix: Obergrenze `_BREAK_MAX_SPEED = 7 m/s` (schneller als Sprint = Artefakt).
3. *Finten beim Einläufer:* Haltephase wird seit dem Fix am *tiefsten* Punkt
   des Laufs verankert, nicht am ersten Unterschreiten der Schwelle.

Bekannte offene Punkte für die manuelle Prüfung:

- Bei `stuttgart_loewen_2026` 00:57 wird Kreuzen für *beide* Teams gemeldet —
  während einer Übergangsphase (kein Kontext) greift der lokale Fallback, und
  Verteidiger, die den Kreuzern folgen, kreuzen selbst. Kandidat für eine
  strengere Fallback-Regel, falls die Videoprüfung das als False Positive
  bestätigt.
- Kreuzen bei 00:00–00:01 (`testvideo2min`) beginnt am Videoanfang —
  Glättungs-/Randeffekt möglich.

## Bekannte Grenzen

- Kein Ballbezug: ein „Kreuzen“ ohne Ball (Freilaufen) ist vom echten Kreuzen
  nicht unterscheidbar.
- Erfolgsquote pro Spielzug (Mock-UI zeigte sie) ist ohne Tor-/Wurfzuordnung
  nicht bestimmbar — bewusst weggelassen statt erfunden.
- Die Angriffskontext-Heuristik versagt bei leerem Feld-Drittel (Kamera-Zoom)
  und in Auszeiten; Events außerhalb eines Kontexts werden konservativ
  unterdrückt (Precision vor Recall).

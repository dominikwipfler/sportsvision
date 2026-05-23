# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "torch>=2.1",
#   "numpy>=1.26",
#   "scikit-learn>=1.4",
#   "matplotlib>=3.8",
# ]
# ///
"""
POC: Contrastive Learning für Handball-Formationserkennung
==========================================================

Ansatz: SimCLR mit DeepSets-Encoder
- Permutation-invariant gegenüber Spielerreihenfolge
- NT-Xent Loss (kontrastiver Verlust)
- Augmentierungen: Jitter, Dropout, Y-Flip, Shift, Permutation

Ausführen (standalone, kein venv nötig):
    uv run poc_contrastive_learning.py

Oder mit bestehendem ML-venv:
    uv run --project . python poc_contrastive_learning.py

Echte Daten: Sobald court_x / court_y in DuckDB befüllt sind (Kalibrierungsfile
vorhanden), load_real_data() aufrufen und an FormationDataset übergeben.
"""

from __future__ import annotations

import io
import random
import sys

# Windows: stdout auf UTF-8 umschalten (deutsche Umlaute, Sonderzeichen)
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F  # noqa: N812
from sklearn.manifold import TSNE
from torch.utils.data import DataLoader, Dataset

# ── Reproduzierbarkeit ────────────────────────────────────────────
torch.manual_seed(42)
np.random.seed(42)
random.seed(42)

# ── Konstanten ────────────────────────────────────────────────────
COURT_W = 40.0  # Feldlänge in Metern (x: linkes Tor → rechtes Tor)
COURT_H = 20.0  # Feldbreite in Metern (y: oben → unten)
N_PLAYERS = 7  # Maximale Spieler pro Team (6 Feldspieler + TW)
N_SAMPLES = 500  # Samples pro Formationstyp
BATCH_SIZE = 64
EPOCHS = 300
LR = 3e-4
TEMPERATURE = 0.5
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


# ══════════════════════════════════════════════════════════════════
# 1. DATENGENERIERUNG (synthetisch)
# ══════════════════════════════════════════════════════════════════


def _make_sample(
    field_xs: np.ndarray,
    field_ys: np.ndarray,
    gk_x: float,
    gk_y: float,
) -> np.ndarray:
    """Fasst 6 Feldspieler + TW zu einem (7, 2)-Array zusammen."""
    positions = np.column_stack([field_xs, field_ys])
    positions = np.vstack([positions, [gk_x, gk_y]])
    return positions.astype(np.float32)


def generate_6_0_defense(n: int) -> np.ndarray:
    """6-0 Abwehr: alle 6 in einer kompakten Linie auf Höhe ~8-12m."""
    samples = []
    for _ in range(n):
        x_line = np.random.uniform(8.0, 12.0)
        xs = np.full(6, x_line) + np.random.normal(0, 0.7, 6)
        ys = np.linspace(2.0, 18.0, 6) + np.random.normal(0, 0.9, 6)
        ys = np.clip(ys, 0.5, 19.5)
        gk_x = np.random.uniform(1.0, 4.0)
        gk_y = np.random.uniform(8.0, 12.0)
        samples.append(_make_sample(xs, ys, gk_x, gk_y))
    return np.array(samples)


def generate_5_1_defense(n: int) -> np.ndarray:
    """5-1 Abwehr: 5 in der Linie + 1 vorgezogener Presser (~3-5m vor der Linie)."""
    samples = []
    for _ in range(n):
        x_line = np.random.uniform(8.0, 11.0)
        xs = np.full(5, x_line) + np.random.normal(0, 0.6, 5)
        ys = np.linspace(2.5, 17.5, 5) + np.random.normal(0, 0.8, 5)
        ys = np.clip(ys, 0.5, 19.5)
        # Presser: weiter vorne, mittig
        x_press = x_line + np.random.uniform(3.0, 6.0)
        y_press = np.random.uniform(6.0, 14.0)
        xs = np.append(xs, x_press)
        ys = np.append(ys, y_press)
        gk_x = np.random.uniform(1.0, 4.0)
        gk_y = np.random.uniform(8.0, 12.0)
        samples.append(_make_sample(xs, ys, gk_x, gk_y))
    return np.array(samples)


def generate_4_2_defense(n: int) -> np.ndarray:
    """4-2 Abwehr: 4 Spieler hinten + 2 davor (Zonendeckung)."""
    samples = []
    for _ in range(n):
        x_back = np.random.uniform(7.0, 10.0)
        x_mid = x_back + np.random.uniform(2.5, 4.5)
        xs_back = np.full(4, x_back) + np.random.normal(0, 0.5, 4)
        ys_back = np.linspace(3.0, 17.0, 4) + np.random.normal(0, 0.8, 4)
        xs_mid = np.full(2, x_mid) + np.random.normal(0, 0.5, 2)
        ys_mid = np.linspace(6.0, 14.0, 2) + np.random.normal(0, 0.8, 2)
        xs = np.concatenate([xs_back, xs_mid])
        ys = np.concatenate([ys_back, ys_mid])
        gk_x = np.random.uniform(1.0, 4.0)
        gk_y = np.random.uniform(8.0, 12.0)
        samples.append(_make_sample(xs, ys, gk_x, gk_y))
    return np.array(samples)


def generate_attack(n: int) -> np.ndarray:
    """Angriff: Spieler verteilt in der gegnerischen Hälfte (x > 20m)."""
    samples = []
    for _ in range(n):
        # Außenspieler, Kreisspieler, Rückraumspieler, Pivot
        xs = np.random.uniform(20.0, 37.0, 6)
        ys = np.random.uniform(1.5, 18.5, 6)
        # Eigener TW bleibt hinten
        gk_x = np.random.uniform(1.0, 5.0)
        gk_y = np.random.uniform(8.0, 12.0)
        samples.append(_make_sample(xs, ys, gk_x, gk_y))
    return np.array(samples)


def generate_transition(n: int) -> np.ndarray:
    """Umschaltspiel: Spieler über das gesamte Feld verteilt (keine klare Struktur)."""
    samples = []
    for _ in range(n):
        xs = np.random.uniform(5.0, 35.0, 6)
        ys = np.random.uniform(1.5, 18.5, 6)
        gk_x = np.random.choice(
            [
                np.random.uniform(1.0, 4.0),
                np.random.uniform(36.0, 39.0),
            ]
        )
        gk_y = np.random.uniform(8.0, 12.0)
        samples.append(_make_sample(xs, ys, gk_x, gk_y))
    return np.array(samples)


FORMATION_GENERATORS = {
    "6-0 Abwehr": generate_6_0_defense,
    "5-1 Abwehr": generate_5_1_defense,
    "4-2 Abwehr": generate_4_2_defense,
    "Angriff": generate_attack,
    "Umschaltspiel": generate_transition,
}


def generate_dataset(n_per_class: int = N_SAMPLES) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Gibt (X, y, label_names) zurück; X hat Shape (total, N_PLAYERS, 2)."""
    all_x, all_y = [], []
    label_names = list(FORMATION_GENERATORS.keys())
    for label_id, (_, gen_fn) in enumerate(FORMATION_GENERATORS.items()):
        positions = gen_fn(n_per_class)
        all_x.append(positions)
        all_y.extend([label_id] * n_per_class)
    return np.concatenate(all_x, axis=0), np.array(all_y), label_names


# ── Echter DuckDB-Loader (nutzen, sobald court_x befüllt ist) ─────


def load_real_data(
    db_path: str,
    match_id: str,
    min_players: int = 4,
) -> tuple[np.ndarray, list[str]]:
    """
    Lädt Frame-Positionen aus DuckDB (court_x, court_y müssen befüllt sein).

    Gibt (X, frame_ids) zurück:
      X: (n_frames, N_PLAYERS, 2) - court-Koordinaten, mit Nullen aufgefüllt
    """
    import duckdb

    con = duckdb.connect(db_path, read_only=True)
    rows = con.execute(
        """
        SELECT frame_id, team, court_x, court_y
        FROM players
        WHERE match_id = ? AND court_x IS NOT NULL
        ORDER BY frame_id, track_id
        """,
        [match_id],
    ).fetchall()
    con.close()

    from collections import defaultdict

    frames: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for frame_id, _team, cx, cy in rows:
        frames[frame_id].append((cx, cy))

    all_frames, frame_ids = [], []
    for fid, positions in sorted(frames.items()):
        if len(positions) < min_players:
            continue
        arr = np.zeros((N_PLAYERS, 2), dtype=np.float32)
        for i, (cx, cy) in enumerate(positions[:N_PLAYERS]):
            arr[i] = [cx, cy]
        all_frames.append(arr)
        frame_ids.append(str(fid))

    return np.array(all_frames), frame_ids


# ══════════════════════════════════════════════════════════════════
# 2. AUGMENTIERUNGEN
# ══════════════════════════════════════════════════════════════════


def augment(positions: np.ndarray) -> np.ndarray:
    """
    Wendet zufällige Augmentierungen auf eine Formation (N, 2) an.

    Alle Augmentierungen sind physikalisch sinnvoll:
    - Jitter: kleine Messfehler / Detektionsungenauigkeit
    - Shift: globale Positionsverschiebung (Kameradrift, Spielzug)
    - Dropout: nicht erkannte Spieler (Okklusionen)
    - Y-Flip: Spiegelung (Formation ist zur Mittellinie symmetrisch)
    - Permutation: keine fixe Spielerreihenfolge im Encoder

    Padding-Einträge (0, 0) werden nicht modifiziert.
    """
    pos = positions.copy()
    valid = pos.sum(-1) != 0.0  # echte Spieler vs. Padding

    # 1. Positions-Jitter (±0.5m)
    pos[valid] += np.random.normal(0, 0.5, pos[valid].shape)

    # 2. Globaler Shift der gesamten Formation (±1m)
    if random.random() < 0.7:
        shift = np.random.normal(0, 1.0, 2)
        pos[valid] += shift

    # 3. Spieler-Dropout: 1 Spieler wird auf Null gesetzt
    if random.random() < 0.5:
        real_indices = np.where(valid)[0]
        if len(real_indices) > 1:
            drop = random.choice(real_indices)
            pos[drop] = 0.0

    # 4. Y-Flip: Spiegelung an der Feldmittellinie
    if random.random() < 0.3:
        pos[valid, 1] = COURT_H - pos[valid, 1]

    # 5. Zufällige Permutation der Spielerreihenfolge
    np.random.shuffle(pos)

    # Koordinaten innerhalb des Feldes halten (Padding bleibt 0)
    valid_after = pos.sum(-1) != 0.0
    pos[valid_after, 0] = np.clip(pos[valid_after, 0], 0.0, COURT_W)
    pos[valid_after, 1] = np.clip(pos[valid_after, 1], 0.0, COURT_H)

    return pos


# ══════════════════════════════════════════════════════════════════
# 3. DATASET
# ══════════════════════════════════════════════════════════════════


class FormationDataset(Dataset):
    """Gibt pro Sample 2 augmentierte Ansichten zurück (SimCLR-Stil)."""

    def __init__(self, positions: np.ndarray, labels: np.ndarray):
        self.positions = positions.astype(np.float32)
        self.labels = labels

    def __len__(self) -> int:
        return len(self.positions)

    def _normalize(self, pos: np.ndarray) -> torch.Tensor:
        """Skaliert court-Koordinaten auf [0, 1]; Padding-Einträge bleiben 0."""
        norm = pos.copy()
        valid = norm.sum(-1) != 0.0
        norm[valid, 0] /= COURT_W
        norm[valid, 1] /= COURT_H
        return torch.from_numpy(norm)

    def __getitem__(self, idx: int) -> tuple[torch.Tensor, torch.Tensor, int]:
        raw = self.positions[idx]
        view1 = self._normalize(augment(raw))
        view2 = self._normalize(augment(raw))
        return view1, view2, int(self.labels[idx])


# ══════════════════════════════════════════════════════════════════
# 4. MODELL (SimCLR mit DeepSets-Encoder)
# ══════════════════════════════════════════════════════════════════


class PlayerMLP(nn.Module):
    """Enkodiert jeden Spieler unabhängig: R² → R^hidden."""

    def __init__(self, hidden: int = 64) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(2, 32),
            nn.LayerNorm(32),
            nn.ReLU(),
            nn.Linear(32, hidden),
            nn.ReLU(),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


class FormationEncoder(nn.Module):
    """
    DeepSets-Encoder: permutation-invariant.

    Verarbeitet alle Spieler mit demselben PlayerMLP, mittelt die Ergebnisse
    (masked mean pool), und erzeugt anschließend ein Formations-Embedding.

    Input:  (B, N, 2)  - B Formationen, je N Spieler
    Output: (B, out_dim)
    """

    def __init__(self, player_hidden: int = 64, out_dim: int = 128) -> None:
        super().__init__()
        self.player_enc = PlayerMLP(player_hidden)
        self.formation_net = nn.Sequential(
            nn.Linear(player_hidden, 128),
            nn.LayerNorm(128),
            nn.ReLU(),
            nn.Linear(128, out_dim),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # Padding-Maske: Einträge nahe (0, 0) ignorieren
        mask = (x.abs().sum(-1) > 1e-6).float().unsqueeze(-1)  # (B, N, 1)

        player_emb = self.player_enc(x)  # (B, N, player_hidden)
        pooled = (player_emb * mask).sum(1) / mask.sum(1).clamp(min=1)  # (B, hidden)
        return self.formation_net(pooled)  # (B, out_dim)


class SimCLR(nn.Module):
    """SimCLR-Modell: Encoder + Projection Head."""

    def __init__(self, encoder_out: int = 128, proj_dim: int = 64) -> None:
        super().__init__()
        self.encoder = FormationEncoder(out_dim=encoder_out)
        self.proj_head = nn.Sequential(
            nn.Linear(encoder_out, 128),
            nn.ReLU(),
            nn.Linear(128, proj_dim),
        )

    def encode(self, x: torch.Tensor) -> torch.Tensor:
        """Liefert Repräsentation vor dem Projection Head (für Visualisierung)."""
        return self.encoder(x)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Liefert L2-normalisierte Projektion (für den Loss)."""
        h = self.encoder(x)
        z = self.proj_head(h)
        return F.normalize(z, dim=-1)


# ══════════════════════════════════════════════════════════════════
# 5. NT-XENT LOSS
# ══════════════════════════════════════════════════════════════════


def nt_xent_loss(
    z1: torch.Tensor, z2: torch.Tensor, temperature: float = TEMPERATURE
) -> torch.Tensor:
    """
    Normalized Temperature-scaled Cross Entropy Loss.

    Für jede Formation im Batch ist (z1_i, z2_i) ein positives Paar.
    Alle anderen 2(B-1) Kombinationen sind negativ.

    z1, z2: (B, D) - L2-normalisierte Projektionen
    """
    B = z1.size(0)  # noqa: N806
    z = torch.cat([z1, z2], dim=0)  # (2B, D)
    sim = torch.mm(z, z.T) / temperature  # (2B, 2B)

    # Diagonale ausblenden (Selbstähnlichkeit)
    eye = torch.eye(2 * B, dtype=torch.bool, device=z.device)
    sim.masked_fill_(eye, float("-inf"))

    # Positiv-Label: z1_i ↔ z2_i (Index i+B) und umgekehrt
    labels = torch.cat(
        [
            torch.arange(B, 2 * B, device=z.device),
            torch.arange(B, device=z.device),
        ]
    )
    return F.cross_entropy(sim, labels)


# ══════════════════════════════════════════════════════════════════
# 6. TRAINING
# ══════════════════════════════════════════════════════════════════


def train_model(model: SimCLR, loader: DataLoader, epochs: int = EPOCHS) -> list[float]:
    model.to(DEVICE)
    optimizer = torch.optim.Adam(model.parameters(), lr=LR, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    losses: list[float] = []
    for epoch in range(epochs):
        model.train()
        epoch_loss = 0.0
        for view1, view2, _ in loader:
            view1, view2 = view1.to(DEVICE), view2.to(DEVICE)
            z1 = model(view1)
            z2 = model(view2)
            loss = nt_xent_loss(z1, z2)

            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            epoch_loss += loss.item()

        scheduler.step()
        avg = epoch_loss / len(loader)
        losses.append(avg)
        if (epoch + 1) % 50 == 0:
            lr_now = scheduler.get_last_lr()[0]
            print(f"  Epoch {epoch + 1:3d}/{epochs}  Loss={avg:.4f}  LR={lr_now:.6f}")

    return losses


# ══════════════════════════════════════════════════════════════════
# 7. EMBEDDING-EXTRAKTION
# ══════════════════════════════════════════════════════════════════


@torch.no_grad()
def extract_embeddings(
    model: SimCLR,
    positions: np.ndarray,
    labels: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Extrahiert Repräsentationen ohne Augmentierung (saubere Basis für t-SNE)."""
    model.eval()
    model.to(DEVICE)

    all_emb: list[np.ndarray] = []
    for raw in positions:
        norm = raw.copy()
        valid = norm.sum(-1) != 0.0
        norm[valid, 0] /= COURT_W
        norm[valid, 1] /= COURT_H
        x = torch.from_numpy(norm).unsqueeze(0).to(DEVICE)
        emb = model.encode(x).squeeze(0).cpu().numpy()
        all_emb.append(emb)

    return np.array(all_emb), labels


# ══════════════════════════════════════════════════════════════════
# 8. VISUALISIERUNG
# ══════════════════════════════════════════════════════════════════

COLORS = ["#2196F3", "#F44336", "#4CAF50", "#FF9800", "#9C27B0"]
MARKERS = ["o", "s", "^", "D", "P"]


def plot_results(
    losses: list[float],
    embeddings: np.ndarray,
    labels: np.ndarray,
    label_names: list[str],
    raw_positions: np.ndarray,
    save_path: str | None = "formation_embeddings.png",
) -> None:
    print("  Berechne t-SNE...")
    tsne = TSNE(n_components=2, perplexity=40, max_iter=1000, random_state=42)
    emb_2d = tsne.fit_transform(embeddings)

    fig, axes = plt.subplots(1, 3, figsize=(18, 6))
    fig.suptitle("SimCLR - Handball-Formationserkennung (POC)", fontsize=13, fontweight="bold")

    # ── Panel 1: Loss-Kurve ────────────────────────────────────────
    ax = axes[0]
    ax.plot(losses, color="#2196F3", linewidth=1.5)
    ax.set_xlabel("Epoch")
    ax.set_ylabel("NT-Xent Loss")
    ax.set_title("Trainings-Verlauf")
    ax.grid(True, alpha=0.3)

    # ── Panel 2: t-SNE-Embeddings ──────────────────────────────────
    ax = axes[1]
    for i, name in enumerate(label_names):
        mask = labels == i
        ax.scatter(
            emb_2d[mask, 0],
            emb_2d[mask, 1],
            c=COLORS[i],
            marker=MARKERS[i],
            label=name,
            alpha=0.45,
            s=14,
            linewidths=0,
        )
    ax.set_title("t-SNE der gelernten Repräsentationen")
    ax.legend(fontsize=8, markerscale=2)
    ax.set_xlabel("t-SNE 1")
    ax.set_ylabel("t-SNE 2")
    ax.grid(True, alpha=0.2)

    # ── Panel 3: Beispiel-Formationen auf dem Feld ─────────────────
    ax = axes[2]
    ax.set_xlim(0, COURT_W)
    ax.set_ylim(0, COURT_H)
    ax.set_aspect("equal")
    ax.set_title("Beispiel-Formationen (je 1 Sample)")
    ax.set_xlabel("Länge (m)")
    ax.set_ylabel("Breite (m)")

    # Feldmarkierungen
    ax.add_patch(
        plt.Rectangle((0, 0), COURT_W, COURT_H, fill=False, edgecolor="gray", linewidth=1.5)
    )
    ax.axvline(x=COURT_W / 2, color="gray", linestyle="--", alpha=0.5, linewidth=1)
    for x_line in [6, 9, 31, 34]:
        ax.axvline(x=x_line, color="lightgray", linestyle=":", alpha=0.7, linewidth=0.8)

    n_per_class = N_SAMPLES
    for i, (name, color, marker) in enumerate(zip(label_names, COLORS, MARKERS, strict=False)):
        sample = raw_positions[i * n_per_class]
        valid = sample.sum(-1) != 0.0
        ax.scatter(
            sample[valid, 0],
            sample[valid, 1],
            c=color,
            marker=marker,
            label=name,
            s=55,
            alpha=0.85,
        )
    ax.legend(fontsize=7, markerscale=1.2)

    plt.tight_layout()
    if save_path:
        plt.savefig(save_path, dpi=150, bbox_inches="tight")
        print(f"  Plot gespeichert: {save_path}")
    plt.show()


# ══════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════


def main() -> None:
    print(f"Device: {DEVICE}")
    print("=" * 55)

    # 1. Daten
    print("Generiere synthetische Formations-Daten...")
    positions, y, label_names = generate_dataset(N_SAMPLES)
    print(f"  {len(positions)} Samples | {len(label_names)} Klassen: {label_names}")

    # 2. Dataset + DataLoader
    dataset = FormationDataset(positions, y)
    loader = DataLoader(dataset, batch_size=BATCH_SIZE, shuffle=True, drop_last=True)

    # 3. Modell
    model = SimCLR(encoder_out=128, proj_dim=64)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"  Modell: {n_params:,} Parameter")

    # 4. Training
    print(f"\nTrainiere {EPOCHS} Epochs...")
    losses = train_model(model, loader, epochs=EPOCHS)
    print(f"  Finaler Loss: {losses[-1]:.4f}")

    # 5. Embeddings extrahieren
    print("\nExtrahiere Embeddings...")
    embeddings, emb_labels = extract_embeddings(model, positions, y)
    print(f"  Shape: {embeddings.shape}")

    # 6. Visualisierung
    print("\nErstelle Visualisierung...")
    plot_results(losses, embeddings, emb_labels, label_names, positions)

    print("\nFertig!")


if __name__ == "__main__":
    main()

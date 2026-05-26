export type MatchStatus = 'processing' | 'done' | 'failed' | 'unknown';

export interface MatchMeta {
  match_id: string;
  file_name: string;
  video_path: string;
  fps: number;
  total_frames: number;
  status: MatchStatus;
  date?: string;
  duration?: string;
  display_name?: string;
  team_a_name?: string;
  team_b_name?: string;
}

export interface MatchStats {
  total_frames: number;
  fps: number;
  duration_seconds: number;
  players_detected: number;
  ball_detection_rate: number;
  player_detection_rate: number;
  possession_a: number;
  possession_b: number;
  player_stats: Array<{
    track_id: number;
    team: string;
    frame_count: number;
    avg_confidence_pct: number;
    distance_m: number;
  }>;
}

const BASE = import.meta.env.VITE_BACKEND_URL || '';

// ── in-flight deduplication ──────────────────────────────────────────────────
// Two concurrent callers for the same resource share one Promise → one request.

let matchesInFlight: Promise<MatchMeta[]> | null = null;

const statsCache = new Map<string, MatchStats>();          // permanent — stats never change
const statsInFlight = new Map<string, Promise<MatchStats | null>>();

// ── public API ───────────────────────────────────────────────────────────────

export async function fetchMatches(): Promise<MatchMeta[]> {
  if (matchesInFlight) return matchesInFlight;
  matchesInFlight = fetch(`${BASE}/api/v1/matches`)
    .then(r => { if (!r.ok) throw new Error('Fehler beim Laden der Matches'); return r.json() as Promise<MatchMeta[]>; })
    .finally(() => { matchesInFlight = null; });
  return matchesInFlight;
}

export async function fetchMatchStats(matchId: string): Promise<MatchStats | null> {
  const cached = statsCache.get(matchId);
  if (cached) return cached;

  const inFlight = statsInFlight.get(matchId);
  if (inFlight) return inFlight;

  const promise = fetch(`${BASE}/api/v1/matches/${matchId}/stats`)
    .then(r => r.ok ? (r.json() as Promise<MatchStats>) : null)
    .then(data => { if (data) statsCache.set(matchId, data); return data; })
    .finally(() => { statsInFlight.delete(matchId); });

  statsInFlight.set(matchId, promise);
  return promise;
}

export interface FormationSummary {
  team: string;
  formations: Record<string, number>;
  dominant: string;
}

export async function fetchFormationSummary(matchId: string): Promise<FormationSummary[] | null> {
  const res = await fetch(`${BASE}/api/v1/matches/${matchId}/formation-summary`);
  if (!res.ok) return null;
  return res.json() as Promise<FormationSummary[]>;
}

export async function deleteMatch(matchId: string): Promise<void> {
  const res = await fetch(`${BASE}/api/v1/matches/${matchId}`, { method: 'DELETE' });
  if (!res.ok) throw new Error('Fehler beim Löschen');
}

export async function patchMatch(
  matchId: string,
  data: { display_name?: string; team_a_name?: string; team_b_name?: string },
): Promise<void> {
  const res = await fetch(`${BASE}/api/v1/matches/${matchId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Fehler beim Speichern');
  // Invalidate the stats cache so team-name updates are reflected on next fetch
  statsCache.delete(matchId);
}

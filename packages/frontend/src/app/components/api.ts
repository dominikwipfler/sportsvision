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

export async function fetchMatches(): Promise<MatchMeta[]> {
  const res = await fetch(`${import.meta.env.VITE_BACKEND_URL || ''}/api/v1/matches`);
  if (!res.ok) throw new Error('Fehler beim Laden der Matches');
  return res.json();
}

export async function fetchMatchStats(matchId: string): Promise<MatchStats | null> {
  const res = await fetch(`${import.meta.env.VITE_BACKEND_URL || ''}/api/v1/matches/${matchId}/stats`);
  if (!res.ok) return null;
  return res.json();
}

export async function patchMatch(
  matchId: string,
  data: { display_name?: string; team_a_name?: string; team_b_name?: string },
): Promise<void> {
  const res = await fetch(`${import.meta.env.VITE_BACKEND_URL || ''}/api/v1/matches/${matchId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Fehler beim Speichern');
}

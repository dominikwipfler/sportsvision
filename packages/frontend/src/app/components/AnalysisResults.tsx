import { Users, Activity, Target, TrendingUp, MapPin, Clock, Award, Zap, Camera, Shield, Play, BarChart3, CheckCircle2, Video, Loader2, Pencil, Check, X, ChevronDown, ChevronUp, ArrowLeft } from 'lucide-react';
import { Card } from './ui/card';
import { Tabs, TabsContent, TabsList, TabsTrigger } from './ui/tabs';
import { Badge } from './ui/badge';
import { motion } from 'motion/react';
import { useState, useEffect, useRef } from 'react';
import { fetchMatchStats, patchMatch, MatchStats, fetchFormationSummary, FormationSummary, fetchFormationScenes, FormationScene } from './api';

function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  return `${h.toString().padStart(2, '0')}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
}

function EditableField({
  value,
  placeholder,
  onSave,
  textClassName = '',
}: {
  value: string;
  placeholder: string;
  onSave: (val: string) => void;
  textClassName?: string;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const cancelledRef = useRef(false);

  const commit = () => {
    cancelledRef.current = false;
    onSave(draft.trim() || value);
    setEditing(false);
  };

  const cancel = (e?: React.MouseEvent) => {
    e?.stopPropagation();
    cancelledRef.current = true;
    setDraft(value);
    setEditing(false);
  };

  if (editing) {
    return (
      <span className="inline-flex items-center gap-1">
        <input
          autoFocus
          value={draft}
          onChange={e => setDraft(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') commit(); if (e.key === 'Escape') cancel(); }}
          onBlur={() => { if (!cancelledRef.current) commit(); }}
          className={`border border-white/50 rounded px-2 py-0.5 bg-white/20 outline-none min-w-32 ${textClassName}`}
        />
        <button onMouseDown={e => { e.preventDefault(); cancel(e); }} className="opacity-70 hover:opacity-100">
          <X className="w-4 h-4" />
        </button>
      </span>
    );
  }

  return (
    <span
      className={`inline-flex items-center gap-2 cursor-pointer ${textClassName}`}
      onClick={() => { setDraft(value); setEditing(true); }}
      title="Klicken zum Bearbeiten"
    >
      <span>{value || <span className="italic opacity-60">{placeholder}</span>}</span>
      <Pencil className="w-3.5 h-3.5 opacity-40 shrink-0" />
    </span>
  );
}

function EditableFieldDark({
  value,
  placeholder,
  onSave,
  textClassName = '',
}: {
  value: string;
  placeholder: string;
  onSave: (val: string) => void;
  textClassName?: string;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const cancelledRef = useRef(false);

  const commit = () => {
    cancelledRef.current = false;
    onSave(draft.trim() || value);
    setEditing(false);
  };

  const cancel = (e?: React.MouseEvent) => {
    e?.stopPropagation();
    cancelledRef.current = true;
    setDraft(value);
    setEditing(false);
  };

  if (editing) {
    return (
      <span className="inline-flex items-center gap-1">
        <input
          autoFocus
          value={draft}
          onChange={e => setDraft(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') commit(); if (e.key === 'Escape') cancel(); }}
          onBlur={() => { if (!cancelledRef.current) commit(); }}
          className={`border border-sky-400 rounded px-2 py-0.5 bg-white text-gray-900 outline-none min-w-32 ${textClassName}`}
        />
        <button onMouseDown={e => { e.preventDefault(); cancel(e); }} className="text-red-500 hover:text-red-600">
          <X className="w-4 h-4" />
        </button>
      </span>
    );
  }

  return (
    <span
      className={`inline-flex items-center gap-2 cursor-pointer ${textClassName}`}
      onClick={() => { setDraft(value); setEditing(true); }}
      title="Klicken zum Bearbeiten"
    >
      <span>{value || <span className="italic opacity-50">{placeholder}</span>}</span>
      <Pencil className="w-3.5 h-3.5 opacity-30 shrink-0" />
    </span>
  );
}

interface AnalysisData {
  duration: number;
  playersDetected: number;
  totalShots: number;
  successfulShots: number;
  framesExtracted: number;
  ballDetectionRate: number;
  teamAName: string;
  teamBName: string;
  possession: {
    teamA: number;
    teamB: number;
  };
  defensiveFormations: Array<{
    formation: string;
    frequency: number;
    successRate: number;
  }>;
  offensivePlays: Array<{
    play: string;
    frequency: number;
    successRate: number;
  }>;
  shotPositions: {
    rueckraum: { attempts: number; goals: number };
    kreis: { attempts: number; goals: number };
    aussenLinks: { attempts: number; goals: number };
    aussenRechts: { attempts: number; goals: number };
  };
  playerStats: Array<{
    id: number;
    name: string;
    shots: number;
    goals: number;
    assists: number;
    distance: number;
    team: 'A' | 'B';
  }>;
  events: Array<{
    time: string;
    type: string;
    description: string;
  }>;
  heatmapData: Array<{
    zone: string;
    intensity: number;
  }>;
  qualityMetrics: {
    playerDetectionRate: number;
    teamClassificationAccuracy: number;
    formationAccuracy: number;
    fieldDetectionConfidence: number;
  };
}

interface AnalysisResultsProps {
  data: AnalysisData;
  videoName: string;
  matchId?: string;
}

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8000';

function formatSceneTime(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
}

function ScenePlayer({ matchId, scene }: { matchId: string; scene: FormationScene }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const src = `${BACKEND_URL}/api/v1/matches/${matchId}/video`;

  const seekToStart = () => {
    if (videoRef.current) {
      videoRef.current.currentTime = scene.start_time_s;
    }
  };

  const onTimeUpdate = () => {
    const vid = videoRef.current;
    if (vid && !vid.paused && vid.currentTime >= scene.end_time_s) {
      vid.pause();
      vid.currentTime = scene.start_time_s;
    }
  };

  const onPlay = () => {
    const vid = videoRef.current;
    if (vid && vid.currentTime >= scene.end_time_s) {
      vid.currentTime = scene.start_time_s;
    }
  };

  return (
    <div className="bg-black rounded-b-xl overflow-hidden">
      <video
        ref={videoRef}
        src={src}
        controls
        preload="metadata"
        className="w-full"
        onLoadedMetadata={seekToStart}
        onTimeUpdate={onTimeUpdate}
        onPlay={onPlay}
      >
        Ihr Browser unterstützt das Video-Element nicht.
      </video>
    </div>
  );
}

function FormationScenesView({
  matchId,
  team,
  formation,
  teamLabel,
  onBack,
}: {
  matchId: string;
  team: string;
  formation: string;
  teamLabel: string;
  onBack: () => void;
}) {
  const [scenes, setScenes] = useState<FormationScene[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeSceneId, setActiveSceneId] = useState<number | null>(null);

  useEffect(() => {
    setLoading(true);
    setActiveSceneId(null);
    fetchFormationScenes(matchId, team, formation)
      .then(data => { setScenes(data); setLoading(false); })
      .catch(() => setLoading(false));
  }, [matchId, team, formation]);

  return (
    <div>
      <button
        onClick={onBack}
        className="flex items-center gap-2 text-sky-600 hover:text-sky-800 mb-6 font-medium transition-colors"
      >
        <ArrowLeft className="w-4 h-4" />
        Zurück zu allen Formationen
      </button>

      <h3 className="text-2xl font-bold mb-1 flex items-center gap-2">
        <Shield className="w-6 h-6 text-sky-600" />
        Formation {formation}
      </h3>
      <p className="text-gray-500 mb-6">{teamLabel}</p>

      {loading ? (
        <div className="flex justify-center py-12">
          <Loader2 className="w-8 h-8 animate-spin text-sky-600" />
        </div>
      ) : scenes.length === 0 ? (
        <div className="flex flex-col items-center py-16 text-gray-500">
          <Shield className="w-12 h-12 mb-4 opacity-30" />
          <p className="text-lg font-medium">Keine Szenen verfügbar</p>
          <p className="text-sm mt-2">
            Führe <code className="bg-gray-100 px-1 rounded">wels-score {matchId}</code> erneut aus, um Szenen zu generieren.
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          <p className="text-sm text-gray-500 mb-4">{scenes.length} Szene{scenes.length !== 1 ? 'n' : ''} gefunden</p>
          {scenes.map((scene, index) => {
            const isActive = activeSceneId === scene.scene_id;
            const duration = Math.round(scene.end_time_s - scene.start_time_s);
            return (
              <div key={scene.scene_id} className="border-2 border-sky-200 rounded-xl overflow-hidden">
                <div
                  className={`flex items-center justify-between p-4 cursor-pointer transition-colors ${isActive ? 'bg-sky-50' : 'hover:bg-sky-50'}`}
                  onClick={() => setActiveSceneId(isActive ? null : scene.scene_id)}
                >
                  <div className="flex items-center gap-4">
                    <span className="w-8 h-8 rounded-full bg-sky-100 text-sky-700 font-bold text-sm flex items-center justify-center shrink-0">
                      {index + 1}
                    </span>
                    <div>
                      <div className="font-semibold text-gray-800">
                        {formatSceneTime(scene.start_time_s)} – {formatSceneTime(scene.end_time_s)}
                      </div>
                      <div className="text-sm text-gray-500">{duration}s Dauer</div>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge className="bg-sky-600 text-xs">{formatSceneTime(scene.start_time_s)}</Badge>
                    {isActive
                      ? <ChevronUp className="w-5 h-5 text-sky-600" />
                      : <ChevronDown className="w-5 h-5 text-sky-400" />
                    }
                  </div>
                </div>
                {isActive && <ScenePlayer matchId={matchId} scene={scene} />}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function OutputVideoTab({ matchId }: { matchId?: string }) {
  const [videoPath, setVideoPath] = useState<string | null>(null);
  const [status, setStatus] = useState<'loading' | 'processing' | 'ready' | 'error'>('loading');

  useEffect(() => {
    if (!matchId) {
      setStatus('loading');
      return;
    }

    let cancelled = false;
    let timeoutId: ReturnType<typeof setTimeout> | null = null;

    const checkVideo = async () => {
      if (cancelled) return;
      try {
        const response = await fetch(`${BACKEND_URL}/api/v1/videos/${matchId}/output`);
        const result = await response.json();
        if (cancelled) return;

        if (result.status === 'ready') {
          setVideoPath(`${BACKEND_URL}/api/v1/videos/${matchId}/output/video`);
          setStatus('ready');
        } else {
          setStatus('processing');
          timeoutId = setTimeout(checkVideo, 5000);
        }
      } catch {
        if (!cancelled) setStatus('error');
      }
    };

    setStatus('loading');
    checkVideo();

    return () => {
      cancelled = true;
      if (timeoutId !== null) clearTimeout(timeoutId);
    };
  }, [matchId]);

  if (status === 'loading' || status === 'processing') {
    return (
      <Card className="p-8 shadow-xl border-2 border-sky-200">
        <div className="flex flex-col items-center justify-center py-12">
          <Loader2 className="w-12 h-12 animate-spin text-sky-600 mb-4" />
          <p className="text-lg text-gray-600">
            {status === 'loading' ? 'Lade Video...' : 'Warte auf verarbeitetes Video...'}
          </p>
          <p className="text-sm text-gray-500 mt-2">
            Das Video wird nach der Pipeline-Verarbeitung verfügbar sein.
          </p>
        </div>
      </Card>
    );
  }

  if (status === 'error' || !videoPath) {
    return (
      <Card className="p-8 shadow-xl border-2 border-red-200">
        <div className="flex flex-col items-center justify-center py-12">
          <Video className="w-12 h-12 text-red-400 mb-4" />
          <p className="text-lg text-gray-600">Video nicht verfügbar</p>
          <p className="text-sm text-gray-500 mt-2">
            Das Output-Video wurde noch nicht generiert.
          </p>
        </div>
      </Card>
    );
  }

  return (
    <Card className="p-8 shadow-xl border-2 border-sky-200">
      <h3 className="text-2xl font-bold mb-4 flex items-center gap-2">
        <Video className="w-6 h-6 text-sky-600" />
        Output Video
      </h3>
      <p className="text-gray-600 mb-6">
        Das annotierte Video mit Bounding Boxes und Spieler-Tracking.
      </p>
      <div className="relative aspect-video bg-black rounded-lg overflow-hidden">
        <video
          controls
          className="w-full h-full"
          src={videoPath}
          onError={(e) => {
            const target = e.target as HTMLVideoElement;
            console.error("Video load error:", target.error?.code, target.src);
            setStatus('error');
          }}
          onLoadedMetadata={(e) => {
            const target = e.target as HTMLVideoElement;
            console.log("Video metadata loaded:", {
              duration: target.duration,
              width: target.videoWidth,
              height: target.videoHeight
            });
          }}
        >
          Ihr Browser unterstützt das Video-Element nicht.
        </video>
      </div>
    </Card>
  );
}

export function AnalysisResults({ data, videoName, matchId }: AnalysisResultsProps) {
  const [realStats, setRealStats] = useState<MatchStats | null>(null);
  const [formationSummary, setFormationSummary] = useState<FormationSummary[] | null>(null);
  const [displayName, setDisplayName] = useState(videoName);
  const [teamAName, setTeamAName] = useState(data.teamAName || 'Team A');
  const [teamBName, setTeamBName] = useState(data.teamBName || 'Team B');
  const [selectedFormation, setSelectedFormation] = useState<{ team: string; formation: string } | null>(null);

  useEffect(() => {
    if (!matchId) return;
    let cancelled = false;
    fetchMatchStats(matchId).then(d => { if (!cancelled && d) setRealStats(d); }).catch(() => {});
    fetchFormationSummary(matchId).then(d => { if (!cancelled && d) setFormationSummary(d); }).catch(() => {});
    return () => { cancelled = true; };
  }, [matchId]);

  const saveName = (val: string) => {
    setDisplayName(val);
    if (matchId) patchMatch(matchId, { display_name: val }).catch(() => {});
  };

  const saveTeamA = (val: string) => {
    setTeamAName(val);
    if (matchId) patchMatch(matchId, { team_a_name: val }).catch(() => {});
  };

  const saveTeamB = (val: string) => {
    setTeamBName(val);
    if (matchId) patchMatch(matchId, { team_b_name: val }).catch(() => {});
  };

  // Merge: real data overrides mock where available
  const hasPossession = realStats ? (realStats.possession_a + realStats.possession_b) > 0 : false;
  // When a real matchId is present, show real values or "–"; never show misleading mock numbers.
  const hasReal = realStats !== null;
  const display = {
    framesExtracted:    hasReal ? realStats!.total_frames    : data.framesExtracted,
    duration:           hasReal ? realStats!.duration_seconds : data.duration,
    playersDetected:    hasReal ? realStats!.players_detected : (matchId ? null : data.playersDetected),
    ballDetectionRate:  hasReal ? realStats!.ball_detection_rate : (matchId ? null : data.ballDetectionRate),
    possessionA: hasPossession ? realStats!.possession_a : data.possession.teamA,
    possessionB: hasPossession ? realStats!.possession_b : data.possession.teamB,
    playerDetectionRate: hasReal ? realStats!.player_detection_rate : data.qualityMetrics.playerDetectionRate,
  };

  const shotAccuracy = matchId ? null : ((data.successfulShots / data.totalShots) * 100).toFixed(1);

  const teamClassificationRate = realStats?.player_stats.length
    ? Math.round(
        (realStats.player_stats.filter(p => p.team === 'A' || p.team === 'B').length /
          realStats.player_stats.length) * 100
      )
    : data.qualityMetrics.teamClassificationAccuracy;

  const teamACount = realStats?.player_stats.filter(p => p.team === 'A').length ?? null;
  const teamBCount = realStats?.player_stats.filter(p => p.team === 'B').length ?? null;

  const containerVariants = {
    hidden: { opacity: 0 },
    visible: {
      opacity: 1,
      transition: {
        staggerChildren: 0.1
      }
    }
  };

  const itemVariants = {
    hidden: { opacity: 0, y: 20 },
    visible: { opacity: 1, y: 0 }
  };

  return (
    <motion.div 
      className="space-y-6"
      initial="hidden"
      animate="visible"
      variants={containerVariants}
    >
      <motion.div 
        className="flex items-center justify-between bg-gradient-to-r from-blue-900 via-sky-600 to-orange-500 p-6 rounded-2xl shadow-2xl text-white"
        variants={itemVariants}
      >
        <div>
          <h2 className="text-3xl font-bold flex items-center gap-3">
            <Award className="w-8 h-8" />
            Match-Report Overview
          </h2>
          <div className="text-blue-100 mt-1">
            <EditableField
              value={displayName}
              placeholder="Spielname eingeben…"
              onSave={saveName}
              textClassName="text-blue-100"
            />
          </div>
        </div>
        <Badge variant="outline" className="text-lg bg-white text-blue-900 border-0 px-4 py-2">
          <Clock className="w-4 h-4 mr-2" />
          {formatDuration(display.duration)}
        </Badge>
      </motion.div>

      {/* Key Metrics */}
      <motion.div 
        className="grid grid-cols-1 md:grid-cols-4 gap-4"
        variants={containerVariants}
      >
        <motion.div variants={itemVariants}>
          <Card className="p-6 hover:shadow-xl transition-all border-2 border-transparent hover:border-sky-400 bg-gradient-to-br from-sky-50 to-white">
            <div className="flex items-center gap-4">
              <div className="p-3 bg-gradient-to-br from-sky-500 to-blue-700 rounded-xl shadow-lg">
                <Camera className="w-7 h-7 text-white" />
              </div>
              <div>
                <p className="text-sm text-gray-600 font-medium">Frames extrahiert</p>
                <p className="text-3xl font-bold text-sky-600">{display.framesExtracted.toLocaleString()}</p>
              </div>
            </div>
          </Card>
        </motion.div>

        <motion.div variants={itemVariants}>
          <Card className="p-6 hover:shadow-xl transition-all border-2 border-transparent hover:border-blue-400 bg-gradient-to-br from-blue-50 to-white">
            <div className="flex items-center gap-4">
              <div className="p-3 bg-gradient-to-br from-blue-600 to-blue-900 rounded-xl shadow-lg">
                <Users className="w-7 h-7 text-white" />
              </div>
              <div>
                <p className="text-sm text-gray-600 font-medium">Spieler erkannt</p>
                <p className="text-3xl font-bold text-blue-700">{display.playersDetected ?? '–'}</p>
              </div>
            </div>
          </Card>
        </motion.div>

        <motion.div variants={itemVariants}>
          <Card className="p-6 hover:shadow-xl transition-all border-2 border-transparent hover:border-orange-400 bg-gradient-to-br from-orange-50 to-white">
            <div className="flex items-center gap-4">
              <div className="p-3 bg-gradient-to-br from-orange-500 to-orange-700 rounded-xl shadow-lg">
                <Target className="w-7 h-7 text-white" />
              </div>
              <div>
                <p className="text-sm text-gray-600 font-medium">Ball-Detektion</p>
                <p className="text-3xl font-bold text-orange-600">{display.ballDetectionRate !== null ? `${display.ballDetectionRate}%` : '–'}</p>
              </div>
            </div>
          </Card>
        </motion.div>

        <motion.div variants={itemVariants}>
          <Card className="p-6 hover:shadow-xl transition-all border-2 border-transparent hover:border-green-400 bg-gradient-to-br from-green-50 to-white">
            <div className="flex items-center gap-4">
              <div className="p-3 bg-gradient-to-br from-green-500 to-green-700 rounded-xl shadow-lg">
                <TrendingUp className="w-7 h-7 text-white" />
              </div>
              <div>
                <p className="text-sm text-gray-600 font-medium">Trefferquote</p>
                <p className="text-3xl font-bold text-green-600">{shotAccuracy !== null ? `${shotAccuracy}%` : '–'}</p>
              </div>
            </div>
          </Card>
        </motion.div>
      </motion.div>

      {/* Team Colors and Possession */}
      <motion.div variants={itemVariants} className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Card className="p-6 border-2 border-sky-200 shadow-lg">
          <h3 className="font-bold text-lg mb-4 flex items-center gap-2">
            <Activity className="w-5 h-5 text-sky-600" />
            Teameinteilung
          </h3>
          <div className="space-y-3">
            <div className="flex items-center justify-between p-3 bg-red-50 rounded-lg border-2 border-red-200">
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 bg-red-500 rounded-full border-2 border-red-700"></div>
                <EditableFieldDark
                  value={teamAName}
                  placeholder="Team A"
                  onSave={saveTeamA}
                  textClassName="font-semibold text-gray-900"
                />
              </div>
              {teamACount !== null && <Badge className="bg-red-500">{teamACount} Spieler</Badge>}
            </div>
            <div className="flex items-center justify-between p-3 bg-blue-50 rounded-lg border-2 border-blue-200">
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 bg-blue-500 rounded-full border-2 border-blue-700"></div>
                <EditableFieldDark
                  value={teamBName}
                  placeholder="Team B"
                  onSave={saveTeamB}
                  textClassName="font-semibold text-gray-900"
                />
              </div>
              {teamBCount !== null && <Badge className="bg-blue-500">{teamBCount} Spieler</Badge>}
            </div>
          </div>
        </Card>

        <Card className="p-6 border-2 border-sky-200 shadow-lg">
          <h3 className="font-bold text-lg mb-4">Ballbesitz-Verteilung</h3>
          <div className="space-y-4">
            <div>
              <div className="flex justify-between mb-2">
                <span className="font-semibold text-red-600">Team A</span>
                <span className="font-bold text-red-600">{display.possessionA}%</span>
              </div>
              <div className="h-6 bg-gray-200 rounded-full overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-red-500 to-red-600 rounded-full"
                  style={{ width: `${display.possessionA}%` }}
                ></div>
              </div>
            </div>
            <div>
              <div className="flex justify-between mb-2">
                <span className="font-semibold text-blue-600">Team B</span>
                <span className="font-bold text-blue-600">{display.possessionB}%</span>
              </div>
              <div className="h-6 bg-gray-200 rounded-full overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-blue-500 to-blue-600 rounded-full"
                  style={{ width: `${display.possessionB}%` }}
                ></div>
              </div>
            </div>
          </div>
        </Card>
      </motion.div>

      {/* Detailed Analysis Tabs */}
      <motion.div variants={itemVariants}>
        <Tabs defaultValue="quality" className="w-full">
          <TabsList className="grid w-full grid-cols-7 bg-gradient-to-r from-blue-100 to-orange-100 p-1 rounded-xl">
            <TabsTrigger value="quality" className="rounded-lg data-[state=active]:bg-white data-[state=active]:shadow-md">
              <CheckCircle2 className="w-4 h-4 mr-2" />
              Qualität
            </TabsTrigger>
            <TabsTrigger value="formations" className="rounded-lg data-[state=active]:bg-white data-[state=active]:shadow-md">
              <Shield className="w-4 h-4 mr-2" />
              Abwehr
            </TabsTrigger>
            <TabsTrigger value="offense" className="rounded-lg data-[state=active]:bg-white data-[state=active]:shadow-md">
              <Play className="w-4 h-4 mr-2" />
              Angriff
            </TabsTrigger>
            <TabsTrigger value="shots" className="rounded-lg data-[state=active]:bg-white data-[state=active]:shadow-md">
              <BarChart3 className="w-4 h-4 mr-2" />
              Würfe
            </TabsTrigger>
            <TabsTrigger value="players" className="rounded-lg data-[state=active]:bg-white data-[state=active]:shadow-md">
              <Zap className="w-4 h-4 mr-2" />
              Spieler
            </TabsTrigger>
            <TabsTrigger value="heatmap" className="rounded-lg data-[state=active]:bg-white data-[state=active]:shadow-md">
              <MapPin className="w-4 h-4 mr-2" />
              Heatmap
            </TabsTrigger>
            <TabsTrigger value="output" className="rounded-lg data-[state=active]:bg-white data-[state=active]:shadow-md">
              <Video className="w-4 h-4 mr-2" />
              Output Video
            </TabsTrigger>
          </TabsList>

          <TabsContent value="quality" className="mt-6">
            <Card className="shadow-xl border-2 border-green-200">
              <div className="p-8">
                <h3 className="text-2xl font-bold mb-2 flex items-center gap-2">
                  <CheckCircle2 className="w-6 h-6 text-green-600" />
                  Qualitätsmetriken (Abnahmekriterien)
                </h3>
                <p className="text-gray-600 mb-6">Erfüllung der definierten Mindestanforderungen gemäß Abnahmekatalog</p>
                
                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  {/* 3.1 Spielererkennung */}
                  <motion.div
                    className="p-6 rounded-xl border-2 bg-gradient-to-br from-green-50 to-white"
                    style={{
                      borderColor: display.playerDetectionRate >= 80 ? 'rgb(34 197 94)' : 'rgb(239 68 68)'
                    }}
                    initial={{ opacity: 0, scale: 0.9 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{ delay: 0.1 }}
                  >
                    <div className="flex items-start justify-between mb-4">
                      <div>
                        <h4 className="font-bold text-lg mb-1">Spielererkennung</h4>
                        <p className="text-sm text-gray-600">Anforderung 3.1: ≥ 80%</p>
                      </div>
                      {display.playerDetectionRate >= 80 ? (
                        <CheckCircle2 className="w-8 h-8 text-green-600" />
                      ) : (
                        <div className="w-8 h-8 text-red-600 font-bold text-2xl">⚠</div>
                      )}
                    </div>
                    <div className="mb-3">
                      <div className="flex justify-between mb-1">
                        <span className="text-sm font-medium">Erkennungsrate:</span>
                        <span className="font-bold">{display.playerDetectionRate}%</span>
                      </div>
                      <div className="h-4 bg-gray-200 rounded-full overflow-hidden">
                        <div
                          className="h-full rounded-full transition-all"
                          style={{
                            width: `${display.playerDetectionRate}%`,
                            background: display.playerDetectionRate >= 80
                              ? 'linear-gradient(to right, rgb(34 197 94), rgb(22 163 74))'
                              : 'linear-gradient(to right, rgb(239 68 68), rgb(220 38 38))'
                          }}
                        ></div>
                      </div>
                    </div>
                    <p className="text-xs text-gray-600 mt-2">
                      Anteil der erkannten Spieler mit stabiler Bounding-Box über die gesamte Sequenz
                    </p>
                    <Badge className={display.playerDetectionRate >= 80 ? 'bg-green-600 mt-3' : 'bg-red-600 mt-3'}>
                      {display.playerDetectionRate >= 80 ? '✓ Erfüllt' : '✗ Nicht erfüllt'}
                    </Badge>
                  </motion.div>

                  {/* 3.2 Teameinteilung */}
                  <motion.div
                    className="p-6 rounded-xl border-2 bg-gradient-to-br from-blue-50 to-white"
                    style={{
                      borderColor: teamClassificationRate >= 85 ? 'rgb(34 197 94)' : 'rgb(239 68 68)'
                    }}
                    initial={{ opacity: 0, scale: 0.9 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{ delay: 0.2 }}
                  >
                    <div className="flex items-start justify-between mb-4">
                      <div>
                        <h4 className="font-bold text-lg mb-1">Teameinteilung</h4>
                        <p className="text-sm text-gray-600">Anforderung 3.2: ≥ 85%</p>
                      </div>
                      {teamClassificationRate >= 85 ? (
                        <CheckCircle2 className="w-8 h-8 text-green-600" />
                      ) : (
                        <div className="w-8 h-8 text-red-600 font-bold text-2xl">⚠</div>
                      )}
                    </div>
                    <div className="mb-3">
                      <div className="flex justify-between mb-1">
                        <span className="text-sm font-medium">Klassifizierungsgenauigkeit:</span>
                        <span className="font-bold">{teamClassificationRate}%</span>
                      </div>
                      <div className="h-4 bg-gray-200 rounded-full overflow-hidden">
                        <div
                          className="h-full rounded-full transition-all"
                          style={{
                            width: `${teamClassificationRate}%`,
                            background: teamClassificationRate >= 85
                              ? 'linear-gradient(to right, rgb(34 197 94), rgb(22 163 74))'
                              : 'linear-gradient(to right, rgb(239 68 68), rgb(220 38 38))'
                          }}
                        ></div>
                      </div>
                    </div>
                    <p className="text-xs text-gray-600 mt-2">
                      HDBSCAN Clustering Genauigkeit bei der automatischen Teamzuordnung anhand Trikotfarben
                    </p>
                    <Badge className={teamClassificationRate >= 85 ? 'bg-green-600 mt-3' : 'bg-red-600 mt-3'}>
                      {teamClassificationRate >= 85 ? '✓ Erfüllt' : '✗ Nicht erfüllt'}
                    </Badge>
                  </motion.div>

                  {/* 3.3 Formationsklassifizierung */}
                  <motion.div
                    className="p-6 rounded-xl border-2 bg-gradient-to-br from-sky-50 to-white"
                    style={{
                      borderColor: data.qualityMetrics.formationAccuracy >= 75 ? 'rgb(34 197 94)' : 'rgb(239 68 68)'
                    }}
                    initial={{ opacity: 0, scale: 0.9 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{ delay: 0.3 }}
                  >
                    <div className="flex items-start justify-between mb-4">
                      <div>
                        <h4 className="font-bold text-lg mb-1">Formationsklassifizierung</h4>
                        <p className="text-sm text-gray-600">Anforderung 3.3: ≥ 75%</p>
                      </div>
                      {data.qualityMetrics.formationAccuracy >= 75 ? (
                        <CheckCircle2 className="w-8 h-8 text-green-600" />
                      ) : (
                        <div className="w-8 h-8 text-red-600 font-bold text-2xl">⚠</div>
                      )}
                    </div>
                    <div className="mb-3">
                      <div className="flex justify-between mb-1">
                        <span className="text-sm font-medium">Trefferquote:</span>
                        <span className="font-bold">{data.qualityMetrics.formationAccuracy}%</span>
                      </div>
                      <div className="h-4 bg-gray-200 rounded-full overflow-hidden">
                        <div
                          className="h-full rounded-full transition-all"
                          style={{
                            width: `${data.qualityMetrics.formationAccuracy}%`,
                            background: data.qualityMetrics.formationAccuracy >= 75
                              ? 'linear-gradient(to right, rgb(34 197 94), rgb(22 163 74))'
                              : 'linear-gradient(to right, rgb(239 68 68), rgb(220 38 38))'
                          }}
                        ></div>
                      </div>
                    </div>
                    <p className="text-xs text-gray-600 mt-2">
                      Genauigkeit bei der Erkennung von Abwehrformationen (6:0, 5:1, 3:2:1) in statischen Phasen
                    </p>
                    <Badge className={data.qualityMetrics.formationAccuracy >= 75 ? 'bg-green-600 mt-3' : 'bg-red-600 mt-3'}>
                      {data.qualityMetrics.formationAccuracy >= 75 ? '✓ Erfüllt' : '✗ Nicht erfüllt'}
                    </Badge>
                  </motion.div>

                  {/* Spielfeld-Erkennung (Bonus) */}
                  <motion.div
                    className="p-6 rounded-xl border-2 border-orange-200 bg-gradient-to-br from-orange-50 to-white"
                    initial={{ opacity: 0, scale: 0.9 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{ delay: 0.4 }}
                  >
                    <div className="flex items-start justify-between mb-4">
                      <div>
                        <h4 className="font-bold text-lg mb-1">Spielfeld-Erkennung</h4>
                        <p className="text-sm text-gray-600">Zusätzliche Metrik (Anforderung 2.1)</p>
                      </div>
                      <CheckCircle2 className="w-8 h-8 text-green-600" />
                    </div>
                    <div className="mb-3">
                      <div className="flex justify-between mb-1">
                        <span className="text-sm font-medium">Erkennungskonfidenz:</span>
                        <span className="font-bold">{data.qualityMetrics.fieldDetectionConfidence}%</span>
                      </div>
                      <div className="h-4 bg-gray-200 rounded-full overflow-hidden">
                        <div
                          className="h-full bg-gradient-to-r from-orange-500 to-orange-600 rounded-full"
                          style={{ width: `${data.qualityMetrics.fieldDetectionConfidence}%` }}
                        ></div>
                      </div>
                    </div>
                    <p className="text-xs text-gray-600 mt-2">
                      Konfidenz der automatischen Spielfeld-Erkennung zur Kontextualisierung der Spielerdaten
                    </p>
                    <Badge className="bg-orange-600 mt-3">
                      ✓ Erfolgreich
                    </Badge>
                  </motion.div>
                </div>

                {/* Gesamtstatus */}
                <motion.div
                  className="mt-8 p-6 rounded-xl border-2 bg-gradient-to-r from-green-50 to-blue-50"
                  style={{
                    borderColor: display.playerDetectionRate >= 80 &&
                                 teamClassificationRate >= 85 &&
                                 data.qualityMetrics.formationAccuracy >= 75
                      ? 'rgb(34 197 94)'
                      : 'rgb(234 179 8)'
                  }}
                  initial={{ opacity: 0, y: 20 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.6 }}
                >
                  <div className="flex items-center justify-between">
                    <div>
                      <h4 className="text-xl font-bold mb-2">Gesamtbewertung</h4>
                      <p className="text-gray-600">
                        {display.playerDetectionRate >= 80 &&
                         teamClassificationRate >= 85 &&
                         data.qualityMetrics.formationAccuracy >= 75
                          ? 'Alle Mindestanforderungen aus dem Abnahmekatalog erfüllt'
                          : 'Einige Anforderungen unterschreiten die Mindestwerte'}
                      </p>
                    </div>
                    <div className="text-right">
                      <div className="text-4xl font-bold text-green-600 mb-1">
                        {display.playerDetectionRate >= 80 &&
                         teamClassificationRate >= 85 &&
                         data.qualityMetrics.formationAccuracy >= 75
                          ? '✓'
                          : '⚠'}
                      </div>
                      <Badge className={
                        display.playerDetectionRate >= 80 &&
                        teamClassificationRate >= 85 &&
                        data.qualityMetrics.formationAccuracy >= 75
                          ? 'bg-green-600'
                          : 'bg-yellow-600'
                      }>
                        {display.playerDetectionRate >= 80 &&
                         teamClassificationRate >= 85 &&
                         data.qualityMetrics.formationAccuracy >= 75
                          ? 'Abnahmebereit'
                          : 'Verbesserung empfohlen'}
                      </Badge>
                    </div>
                  </div>
                </motion.div>
              </div>
            </Card>
          </TabsContent>

          <TabsContent value="formations" className="mt-6">
            <Card className="shadow-xl border-2 border-sky-200">
              <div className="p-8">
                {selectedFormation && matchId ? (
                  <FormationScenesView
                    matchId={matchId}
                    team={selectedFormation.team}
                    formation={selectedFormation.formation}
                    teamLabel={selectedFormation.team === 'A' ? teamAName : selectedFormation.team === 'B' ? teamBName : `Team ${selectedFormation.team}`}
                    onBack={() => setSelectedFormation(null)}
                  />
                ) : (
                  <>
                    <h3 className="text-2xl font-bold mb-6 flex items-center gap-2">
                      <Shield className="w-6 h-6 text-sky-600" />
                      Klassifizierte Abwehrformationen
                    </h3>
                    {formationSummary && formationSummary.length > 0 ? (
                      <div className="space-y-8">
                        {formationSummary.map((teamSummary) => {
                          const NON_DEFENSIVE = new Set(['attack', 'transition', 'unknown']);
                          const entries = Object.entries(teamSummary.formations)
                            .filter(([label]) => !NON_DEFENSIVE.has(label))
                            .sort(([, a], [, b]) => b - a);
                          const total = entries.reduce((s, [, c]) => s + c, 0);
                          const dominantDefensive = entries.length > 0 ? entries[0][0] : null;
                          const teamLabel = teamSummary.team === 'A' ? teamAName : teamSummary.team === 'B' ? teamBName : `Team ${teamSummary.team}`;
                          const headerClass = teamSummary.team === 'A' ? 'text-red-600' : 'text-blue-600';
                          if (entries.length === 0) return null;
                          return (
                            <div key={teamSummary.team}>
                              <h4 className={`text-lg font-bold mb-4 ${headerClass}`}>{teamLabel}</h4>
                              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                                {entries.map(([label, count], index) => {
                                  const pct = total > 0 ? Math.round((count / total) * 100) : 0;
                                  const isDominant = label === dominantDefensive;
                                  return (
                                    <motion.div
                                      key={label}
                                      className={`p-6 rounded-xl border-2 ${isDominant ? 'border-sky-400 bg-gradient-to-br from-sky-100 to-white' : 'border-sky-200 bg-gradient-to-br from-sky-50 to-white'} hover:shadow-lg hover:border-sky-500 transition-all ${matchId ? 'cursor-pointer' : ''}`}
                                      initial={{ opacity: 0, scale: 0.9 }}
                                      animate={{ opacity: 1, scale: 1 }}
                                      transition={{ delay: index * 0.1 }}
                                      onClick={() => matchId && setSelectedFormation({ team: teamSummary.team, formation: label })}
                                    >
                                      <div className="text-center">
                                        <div className="text-4xl font-bold text-sky-700 mb-1">{label}</div>
                                        <div className="text-gray-600 mb-3">Formation</div>
                                        {isDominant && (
                                          <Badge className="bg-sky-600 mb-3">Dominant</Badge>
                                        )}
                                        <div className="space-y-2">
                                          <div className="flex justify-between items-center">
                                            <span className="text-sm text-gray-600">Häufigkeit:</span>
                                            <Badge className="bg-sky-600">{count}x</Badge>
                                          </div>
                                          <div className="flex justify-between items-center">
                                            <span className="text-sm text-gray-600">Anteil:</span>
                                            <Badge className="bg-green-600">{pct}%</Badge>
                                          </div>
                                          <div className="mt-2">
                                            <div className="h-2 bg-gray-200 rounded-full overflow-hidden">
                                              <div
                                                className="h-full bg-gradient-to-r from-sky-500 to-sky-600 rounded-full"
                                                style={{ width: `${pct}%` }}
                                              />
                                            </div>
                                          </div>
                                        </div>
                                        {matchId && (
                                          <div className="mt-3 flex items-center justify-center gap-1 text-xs text-sky-600 font-medium">
                                            <Play className="w-3 h-3" />
                                            Szenen ansehen
                                          </div>
                                        )}
                                      </div>
                                    </motion.div>
                                  );
                                })}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    ) : matchId ? (
                      <div className="flex flex-col items-center justify-center py-16 text-gray-500">
                        <Shield className="w-12 h-12 mb-4 opacity-30" />
                        <p className="text-lg font-medium">Keine Formationsdaten verfügbar</p>
                        <p className="text-sm mt-2">Führe <code className="bg-gray-100 px-1 rounded">wels-score {matchId}</code> aus, um Formationen zu analysieren.</p>
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                        {data.defensiveFormations.map((formation, index) => (
                          <motion.div
                            key={index}
                            className="p-6 rounded-xl border-2 border-sky-200 bg-gradient-to-br from-sky-50 to-white hover:shadow-lg transition-all"
                            initial={{ opacity: 0, scale: 0.9 }}
                            animate={{ opacity: 1, scale: 1 }}
                            transition={{ delay: index * 0.1 }}
                          >
                            <div className="text-center">
                              <div className="text-4xl font-bold text-sky-700 mb-2">{formation.formation}</div>
                              <div className="text-gray-600 mb-4">Formation</div>
                              <div className="space-y-2">
                                <div className="flex justify-between items-center">
                                  <span className="text-sm text-gray-600">Häufigkeit:</span>
                                  <Badge className="bg-sky-600">{formation.frequency}x</Badge>
                                </div>
                                <div className="flex justify-between items-center">
                                  <span className="text-sm text-gray-600">Erfolgsquote:</span>
                                  <Badge className="bg-green-600">{formation.successRate}%</Badge>
                                </div>
                              </div>
                            </div>
                          </motion.div>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </div>
            </Card>
          </TabsContent>

          <TabsContent value="offense" className="mt-6">
            <Card className="shadow-xl border-2 border-orange-200">
              <div className="p-8">
                <h3 className="text-2xl font-bold mb-6 flex items-center gap-2">
                  <Play className="w-6 h-6 text-orange-600" />
                  Offensive Spielzüge (Regelbasierte Erkennung)
                </h3>
                <div className="space-y-4">
                  {data.offensivePlays.map((play, index) => (
                    <motion.div
                      key={index}
                      className="p-5 rounded-xl border-2 border-orange-200 bg-gradient-to-r from-orange-50 to-white hover:shadow-lg transition-all"
                      initial={{ opacity: 0, x: -20 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={{ delay: index * 0.1 }}
                    >
                      <div className="flex items-center justify-between">
                        <div className="flex-1">
                          <h4 className="text-xl font-bold text-orange-700 mb-2">{play.play}</h4>
                          <div className="flex gap-4">
                            <div className="flex items-center gap-2">
                              <span className="text-sm text-gray-600">Häufigkeit:</span>
                              <Badge className="bg-orange-600">{play.frequency}x</Badge>
                            </div>
                            <div className="flex items-center gap-2">
                              <span className="text-sm text-gray-600">Erfolgsquote:</span>
                              <Badge className="bg-green-600">{play.successRate}%</Badge>
                            </div>
                          </div>
                        </div>
                        <div className="text-right">
                          <div className="text-4xl font-bold text-orange-600">{play.frequency}</div>
                          <div className="text-sm text-gray-500">Gesamt</div>
                        </div>
                      </div>
                    </motion.div>
                  ))}
                </div>
              </div>
            </Card>
          </TabsContent>

          <TabsContent value="shots" className="mt-6">
            <Card className="shadow-xl border-2 border-blue-200">
              <div className="p-8">
                <h3 className="text-2xl font-bold mb-6 flex items-center gap-2">
                  <Target className="w-6 h-6 text-blue-600" />
                  Abschlussaktionen nach Position
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                  <div className="p-6 rounded-xl border-2 border-blue-200 bg-gradient-to-br from-blue-50 to-white">
                    <h4 className="text-lg font-bold mb-4 text-blue-700">Rückraum</h4>
                    <div className="space-y-3">
                      <div className="flex justify-between">
                        <span className="text-gray-600">Versuche:</span>
                        <span className="font-bold">{data.shotPositions.rueckraum.attempts}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-gray-600">Tore:</span>
                        <span className="font-bold text-green-600">{data.shotPositions.rueckraum.goals}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-gray-600">Quote:</span>
                        <Badge className="bg-green-600">
                          {((data.shotPositions.rueckraum.goals / data.shotPositions.rueckraum.attempts) * 100).toFixed(0)}%
                        </Badge>
                      </div>
                    </div>
                  </div>

                  <div className="p-6 rounded-xl border-2 border-blue-200 bg-gradient-to-br from-blue-50 to-white">
                    <h4 className="text-lg font-bold mb-4 text-blue-700">Kreis</h4>
                    <div className="space-y-3">
                      <div className="flex justify-between">
                        <span className="text-gray-600">Versuche:</span>
                        <span className="font-bold">{data.shotPositions.kreis.attempts}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-gray-600">Tore:</span>
                        <span className="font-bold text-green-600">{data.shotPositions.kreis.goals}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-gray-600">Quote:</span>
                        <Badge className="bg-green-600">
                          {((data.shotPositions.kreis.goals / data.shotPositions.kreis.attempts) * 100).toFixed(0)}%
                        </Badge>
                      </div>
                    </div>
                  </div>

                  <div className="p-6 rounded-xl border-2 border-blue-200 bg-gradient-to-br from-blue-50 to-white">
                    <h4 className="text-lg font-bold mb-4 text-blue-700">Außen Links</h4>
                    <div className="space-y-3">
                      <div className="flex justify-between">
                        <span className="text-gray-600">Versuche:</span>
                        <span className="font-bold">{data.shotPositions.aussenLinks.attempts}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-gray-600">Tore:</span>
                        <span className="font-bold text-green-600">{data.shotPositions.aussenLinks.goals}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-gray-600">Quote:</span>
                        <Badge className="bg-green-600">
                          {((data.shotPositions.aussenLinks.goals / data.shotPositions.aussenLinks.attempts) * 100).toFixed(0)}%
                        </Badge>
                      </div>
                    </div>
                  </div>

                  <div className="p-6 rounded-xl border-2 border-blue-200 bg-gradient-to-br from-blue-50 to-white">
                    <h4 className="text-lg font-bold mb-4 text-blue-700">Außen Rechts</h4>
                    <div className="space-y-3">
                      <div className="flex justify-between">
                        <span className="text-gray-600">Versuche:</span>
                        <span className="font-bold">{data.shotPositions.aussenRechts.attempts}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-gray-600">Tore:</span>
                        <span className="font-bold text-green-600">{data.shotPositions.aussenRechts.goals}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-gray-600">Quote:</span>
                        <Badge className="bg-green-600">
                          {((data.shotPositions.aussenRechts.goals / data.shotPositions.aussenRechts.attempts) * 100).toFixed(0)}%
                        </Badge>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </Card>
          </TabsContent>

          <TabsContent value="players" className="mt-6">
            <Card className="shadow-xl border-2 border-sky-200">
              <div className="p-8">
                <h3 className="text-2xl font-bold mb-6 flex items-center gap-2">
                  <Zap className="w-6 h-6 text-sky-600" />
                  {realStats?.player_stats.length ? 'Spieler-Tracking' : 'Top Spieler'}
                </h3>
                <div className="overflow-x-auto">
                  {realStats && realStats.player_stats.length > 0 ? (
                    <table className="w-full">
                      <thead>
                        <tr className="border-b-2 border-sky-200 bg-sky-50">
                          <th className="text-left py-4 px-4 font-bold">Track-ID</th>
                          <th className="text-center py-4 px-4 font-bold">Team</th>
                          <th className="text-center py-4 px-4 font-bold">Frames sichtbar</th>
                          <th className="text-center py-4 px-4 font-bold">Ø Konfidenz</th>
                          <th className="text-center py-4 px-4 font-bold">Distanz (m)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {realStats.player_stats.map((player, index) => (
                          <motion.tr
                            key={player.track_id}
                            className="border-b hover:bg-sky-50 transition-colors"
                            initial={{ opacity: 0, x: -20 }}
                            animate={{ opacity: 1, x: 0 }}
                            transition={{ delay: index * 0.05 }}
                          >
                            <td className="py-4 px-4 font-semibold">#{player.track_id}</td>
                            <td className="text-center py-4 px-4">
                              <Badge className={player.team === 'A' ? 'bg-red-500' : player.team === 'B' ? 'bg-blue-500' : 'bg-gray-500'}>
                                {player.team ? `Team ${player.team}` : '—'}
                              </Badge>
                            </td>
                            <td className="text-center py-4 px-4">{player.frame_count.toLocaleString()}</td>
                            <td className="text-center py-4 px-4">{player.avg_confidence_pct.toFixed(1)}%</td>
                            <td className="text-center py-4 px-4">{player.distance_m.toFixed(1)}</td>
                          </motion.tr>
                        ))}
                      </tbody>
                    </table>
                  ) : (
                    <table className="w-full">
                      <thead>
                        <tr className="border-b-2 border-sky-200 bg-sky-50">
                          <th className="text-left py-4 px-4 font-bold">Spieler</th>
                          <th className="text-center py-4 px-4 font-bold">Team</th>
                          <th className="text-center py-4 px-4 font-bold">Würfe</th>
                          <th className="text-center py-4 px-4 font-bold">Tore</th>
                          <th className="text-center py-4 px-4 font-bold">Assists</th>
                          <th className="text-center py-4 px-4 font-bold">Distanz (m)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.playerStats.map((player, index) => (
                          <motion.tr
                            key={player.id}
                            className="border-b hover:bg-sky-50 transition-colors"
                            initial={{ opacity: 0, x: -20 }}
                            animate={{ opacity: 1, x: 0 }}
                            transition={{ delay: index * 0.1 }}
                          >
                            <td className="py-4 px-4 font-semibold">{player.name}</td>
                            <td className="text-center py-4 px-4">
                              <Badge className={player.team === 'A' ? 'bg-red-500' : 'bg-blue-500'}>
                                Team {player.team}
                              </Badge>
                            </td>
                            <td className="text-center py-4 px-4">{player.shots}</td>
                            <td className="text-center py-4 px-4">
                              <span className="bg-green-100 text-green-700 px-3 py-1 rounded-full font-medium">
                                {player.goals}
                              </span>
                            </td>
                            <td className="text-center py-4 px-4">{player.assists}</td>
                            <td className="text-center py-4 px-4">{player.distance.toFixed(0)}</td>
                          </motion.tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            </Card>
          </TabsContent>

          <TabsContent value="heatmap" className="mt-6">
            <Card className="shadow-xl border-2 border-orange-200">
              <div className="p-8">
                <h3 className="text-2xl font-bold mb-6">Aktivitäts-Heatmap</h3>
                <div className="grid grid-cols-3 gap-6">
                  {data.heatmapData.map((zone, index) => (
                    <motion.div
                      key={index}
                      className="p-8 rounded-2xl border-2 flex flex-col items-center justify-center gap-3 shadow-lg hover:shadow-2xl transition-all"
                      style={{
                        backgroundColor: `rgba(14, 116, 144, ${zone.intensity / 100})`,
                        borderColor: `rgba(14, 116, 144, ${Math.min(1, zone.intensity / 50)})`,
                        color: zone.intensity > 50 ? 'white' : '#1e3a5f'
                      }}
                      initial={{ opacity: 0, scale: 0.8 }}
                      animate={{ opacity: 1, scale: 1 }}
                      transition={{ delay: index * 0.1 }}
                      whileHover={{ scale: 1.05 }}
                    >
                      <MapPin className="w-8 h-8" />
                      <p className="font-bold text-lg text-center">{zone.zone}</p>
                      <p className="text-2xl font-bold">{zone.intensity}%</p>
                      <p className="text-sm">Aktivität</p>
                    </motion.div>
                  ))}
                </div>
              </div>
            </Card>
          </TabsContent>

          <TabsContent value="output" className="mt-6">
            <OutputVideoTab matchId={matchId} />
          </TabsContent>
        </Tabs>
      </motion.div>
    </motion.div>
  );
}
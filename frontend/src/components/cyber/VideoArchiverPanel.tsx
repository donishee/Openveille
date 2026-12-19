import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  Download,
  Film,
  Loader2,
  Play,
  Printer,
  Search,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { VideoProbeResponse, VideoVerifyResponse } from "../../types/api";
import { formatFullDate, getProxiedImageUrl } from "../../utils/safe";

const QUALITY_OPTIONS = [
  { id: "best_mp4", label: "Meilleure qualité MP4 (Auto HD/4K — Recommandé)" },
  { id: "best_raw", label: "Qualité maximale brute (4K / Source native)" },
  { id: "1080p", label: "Full HD 1080p (MP4)" },
  { id: "720p", label: "HD 720p (MP4 léger)" },
  { id: "audio_mp3", label: "Audio seul MP3 192 kbps (Discours / Radio)" },
] as const;

function formatBytes(bytes: number): string {
  if (!bytes) return "—";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} Ko`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} Mo`;
}

function formatDuration(sec?: number | null): string {
  if (!sec || sec <= 0) return "—";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function VideoArchiverPanel() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const mediaProxyEnabled = useDeskStore((s) => s.mediaProxyEnabled);
  const qc = useQueryClient();

  const [urlInput, setUrlInput] = useState("");
  const [qualityMode, setQualityMode] = useState("best_mp4");
  const [caseId, setCaseId] = useState<string>("");
  const [probeResult, setProbeResult] = useState<VideoProbeResponse | null>(null);
  const [playingId, setPlayingId] = useState<number | null>(null);
  const [verifyMap, setVerifyMap] = useState<Record<number, VideoVerifyResponse>>({});

  const statusQuery = useQuery({
    queryKey: ["videos-status"],
    queryFn: () => api.getVideosStatus(),
  });

  const casesQuery = useQuery({
    queryKey: ["cases"],
    queryFn: () => api.getCases(),
  });

  const videosQuery = useQuery({
    queryKey: ["video-archives"],
    queryFn: () => api.listVideoArchives(),
    refetchInterval: (query) => {
      const list = query.state.data || [];
      return list.some((v) => v.status === "downloading" || v.status === "processing" || v.status === "queued")
        ? 2500
        : false;
    },
  });

  const probeMut = useMutation({
    mutationFn: () => api.probeVideoUrl(urlInput.trim()),
    onSuccess: (res) => {
      setProbeResult(res);
      pushToast(`Vidéo détectée (${res.platform}) — qualité max : ${res.best_resolution}.`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const downloadMut = useMutation({
    mutationFn: () =>
      api.startVideoDownload({
        url: urlInput.trim(),
        quality_mode: qualityMode,
        case_id: caseId ? Number(caseId) : null,
      }),
    onSuccess: (res) => {
      setUrlInput("");
      setProbeResult(null);
      qc.invalidateQueries({ queryKey: ["video-archives"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast(`Capture vidéo lancée (${res.seal_code}) en qualité ${qualityMode}…`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const verifyMut = useMutation({
    mutationFn: (id: number) => api.verifyVideoArchive(id),
    onSuccess: (res) => {
      setVerifyMap((prev) => ({ ...prev, [res.archive_id]: res }));
      pushToast(res.reason, res.valid ? "success" : "error");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.deleteVideoArchive(id),
    onSuccess: (_res, id) => {
      if (playingId === id) setPlayingId(null);
      qc.invalidateQueries({ queryKey: ["video-archives"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast("Archive vidéo supprimée.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const st = statusQuery.data;
  const videos = videosQuery.data || [];
  const playingVideo = videos.find((v) => v.id === playingId) || null;
  const probeThumb = probeResult ? getProxiedImageUrl(probeResult.thumbnail_url, null, mediaProxyEnabled) : null;

  return (
    <div className="space-y-5">
      {/* Formulaire de capture */}
      <div className="rounded-xl border border-cyan-500/30 bg-slate-900/80 p-4 space-y-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-extrabold text-white flex items-center gap-2">
              <Film className="h-4 w-4 text-cyan-400" aria-hidden="true" />
              Capture &amp; Archivage Vidéo OSINT (Meilleure Qualité + Scellé SHA-256)
            </h2>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Collez un lien <strong>Facebook, TikTok (sans filigrane), YouTube, X/Twitter, Instagram, Telegram, Vimeo, Dailymotion</strong> (+1 800 sites). Fusion HD/4K via <code>yt-dlp</code> + <code>curl_cffi</code> + <code>ffmpeg</code>.
            </p>
          </div>
          {st && (
            <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
              <span className="rounded border border-emerald-500/40 bg-emerald-950/35 px-2 py-0.5 font-mono text-emerald-200">
                yt-dlp {st.yt_dlp_version || "OK"}
              </span>
              <span
                className={`rounded border px-2 py-0.5 font-semibold ${
                  st.ffmpeg_available
                    ? "border-sky-500/40 bg-sky-950/35 text-sky-200"
                    : "border-amber-500/40 bg-amber-950/35 text-amber-200"
                }`}
              >
                {st.ffmpeg_available ? `FFmpeg OK (${st.ffmpeg_source})` : "FFmpeg absent"}
              </span>
              {st.curl_cffi_available && (
                <span className="rounded border border-violet-500/40 bg-violet-950/35 px-2 py-0.5 text-violet-200">
                  Anti-403 Chrome
                </span>
              )}
            </div>
          )}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (urlInput.trim()) downloadMut.mutate();
          }}
          className="space-y-2.5"
        >
          <div className="flex flex-wrap gap-2">
            <input
              type="url"
              required
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              placeholder="https://www.tiktok.com/... ou https://www.facebook.com/watch/... ou https://youtu.be/..."
              className="flex-1 min-w-[260px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
            />
            <button
              type="button"
              disabled={!urlInput.trim() || probeMut.isPending}
              onClick={() => probeMut.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-40"
            >
              {probeMut.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Search className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>Analyser (Aperçu)</span>
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <select
              aria-label="Qualité vidéo"
              value={qualityMode}
              onChange={(e) => setQualityMode(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-200"
            >
              {QUALITY_OPTIONS.map((q) => (
                <option key={q.id} value={q.id}>
                  {q.label}
                </option>
              ))}
            </select>

            <select
              aria-label="Rattacher à un dossier d'enquête"
              value={caseId}
              onChange={(e) => setCaseId(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-200"
            >
              <option value="">Sans dossier (Coffre Vidéo général)</option>
              {(casesQuery.data || []).map((c) => (
                <option key={c.id} value={String(c.id)}>
                  Dossier {c.code_ref} — {c.title}
                </option>
              ))}
            </select>

            <button
              type="submit"
              disabled={!urlInput.trim() || downloadMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-bold text-white hover:bg-cyan-500 disabled:opacity-50"
            >
              {downloadMut.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>Télécharger &amp; Sceller (SHA-256)</span>
            </button>
          </div>
        </form>

        {/* Aperçu pré-téléchargement */}
        {probeResult && (
          <div className="rounded-xl border border-sky-500/35 bg-slate-950/90 p-3 flex flex-wrap gap-3 items-center">
            {probeThumb && (
              <img
                src={probeThumb}
                alt=""
                className="w-32 h-20 object-cover rounded-lg border border-slate-800 shrink-0"
              />
            )}
            <div className="flex-1 min-w-[200px] space-y-1 text-xs">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="rounded bg-cyan-500/20 border border-cyan-500/40 px-2 py-0.5 text-[10px] font-bold text-cyan-200">
                  {probeResult.platform}
                </span>
                <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-bold text-emerald-200">
                  Max : {probeResult.best_resolution}
                </span>
                <span className="text-slate-400">Durée : {formatDuration(probeResult.duration_sec)}</span>
              </div>
              <div className="font-bold text-white line-clamp-1">{probeResult.title}</div>
              <div className="text-[11px] text-slate-400">
                Auteur : {probeResult.uploader || "Non renseigné"}
                {probeResult.available_heights.length > 0 && (
                  <> · Formats : {probeResult.available_heights.map((h) => `${h}p`).join(", ")}</>
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Lecteur intégré HTML5 */}
      {playingVideo && playingVideo.status === "completed" && (
        <div className="rounded-xl border border-cyan-500/45 bg-slate-950 p-3.5 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="text-xs font-bold text-white truncate">
              <span className="font-mono text-cyan-300 mr-2">{playingVideo.seal_code}</span>
              {playingVideo.title}
            </div>
            <button
              type="button"
              onClick={() => setPlayingId(null)}
              aria-label="Fermer le lecteur"
              className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          {playingVideo.quality_mode === "audio_mp3" ? (
            <audio controls autoPlay src={`/api/videos/${playingVideo.id}/stream`} className="w-full" />
          ) : (
            <video
              controls
              autoPlay
              src={`/api/videos/${playingVideo.id}/stream`}
              className="w-full max-h-[420px] rounded-lg bg-black"
            />
          )}
        </div>
      )}

      {/* Coffre des vidéos archivées */}
      <div className="space-y-2.5">
        <h3 className="text-xs font-extrabold uppercase tracking-wider text-slate-300">
          Coffre Vidéos Archivées ({videos.length})
        </h3>
        {videos.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-8 text-center text-xs text-slate-400">
            Aucune vidéo archivée pour le moment. Collez un lien Facebook, TikTok, YouTube, X ou Instagram ci-dessus pour capturer la meilleure qualité avec empreinte SHA-256.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {videos.map((v) => {
              const thumb = getProxiedImageUrl(v.thumbnail_url, null, mediaProxyEnabled);
              const verif = verifyMap[v.id];
              return (
                <article
                  key={v.id}
                  className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5 space-y-2.5 flex flex-col justify-between"
                >
                  <div className="flex gap-3">
                    {thumb ? (
                      <img
                        src={thumb}
                        alt=""
                        className="w-28 h-20 object-cover rounded-lg border border-slate-800 shrink-0 bg-slate-950"
                      />
                    ) : (
                      <div className="w-28 h-20 rounded-lg border border-slate-800 bg-slate-950 flex items-center justify-center shrink-0">
                        <Film className="h-6 w-6 text-slate-600" aria-hidden="true" />
                      </div>
                    )}
                    <div className="flex-1 min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                        <span className="rounded bg-cyan-500/20 border border-cyan-500/40 px-1.5 py-0.5 font-mono font-bold text-cyan-200">
                          {v.seal_code}
                        </span>
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 font-semibold text-slate-200">
                          {v.platform}
                        </span>
                        {v.resolution_label && (
                          <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 font-bold text-emerald-200">
                            {v.resolution_label}
                          </span>
                        )}
                      </div>
                      <h4 className="text-xs font-bold text-white line-clamp-2">{v.title}</h4>
                      <div className="text-[10px] text-slate-400">
                        {v.uploader ? `${v.uploader} · ` : ""}
                        {formatDuration(v.duration_sec)} · {formatBytes(v.file_size_bytes)} · {formatFullDate(v.created_at)}
                      </div>
                    </div>
                  </div>

                  {/* Barre de progression ou erreur */}
                  {(v.status === "downloading" || v.status === "processing" || v.status === "queued") && (
                    <div className="space-y-1">
                      <div className="flex justify-between text-[10px] text-cyan-300 font-semibold">
                        <span>{v.status === "processing" ? "Fusion FFmpeg + calcul SHA-256..." : "Téléchargement haute qualité..."}</span>
                        <span>{v.progress_pct}%</span>
                      </div>
                      <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                        <div className="h-full bg-cyan-500 transition-all" style={{ width: `${Math.max(8, v.progress_pct)}%` }} />
                      </div>
                    </div>
                  )}

                  {v.status === "failed" && (
                    <div className="rounded-lg border border-rose-500/40 bg-rose-950/35 px-2.5 py-1.5 text-[11px] text-rose-200">
                      Échec : {v.error_msg || "Flux protégé ou indisponible (si contenu privé, placez cookies.txt dans data/)."}
                    </div>
                  )}

                  {v.sha256 && (
                    <div className="rounded-lg bg-slate-950 border border-slate-800 px-2 py-1 font-mono text-[10px] text-cyan-300 truncate flex items-center justify-between gap-2">
                      <span className="truncate">SHA-256 : {v.sha256}</span>
                      <button
                        type="button"
                        onClick={() => {
                          void navigator.clipboard?.writeText(v.sha256);
                          pushToast("SHA-256 vidéo copié.", "info");
                        }}
                        className="text-slate-400 hover:text-white shrink-0"
                        title="Copier SHA-256"
                      >
                        <Copy className="h-3 w-3" aria-hidden="true" />
                      </button>
                    </div>
                  )}

                  {verif && (
                    <div
                      className={`rounded-lg border px-2 py-1 text-[10px] font-semibold flex items-center gap-1.5 ${
                        verif.valid
                          ? "border-emerald-500/40 bg-emerald-950/35 text-emerald-200"
                          : "border-rose-500/50 bg-rose-950/45 text-rose-200"
                      }`}
                    >
                      {verif.valid ? <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> : <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />}
                      <span>{verif.reason}</span>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-1.5 pt-1 border-t border-slate-800/70">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {v.status === "completed" && (
                        <>
                          <button
                            type="button"
                            onClick={() => setPlayingId(v.id)}
                            className="inline-flex items-center gap-1 rounded-lg bg-cyan-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-cyan-500"
                          >
                            <Play className="h-3 w-3" aria-hidden="true" />
                            Lire
                          </button>
                          <a
                            href={`/api/videos/${v.id}/download`}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                          >
                            <Download className="h-3 w-3" aria-hidden="true" />
                            Télécharger
                          </a>
                          <a
                            href={`/api/videos/${v.id}/certificate`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                          >
                            <Printer className="h-3 w-3" aria-hidden="true" />
                            Certificat
                          </a>
                          <button
                            type="button"
                            onClick={() => verifyMut.mutate(v.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-2 py-1 text-[11px] text-emerald-200 hover:bg-emerald-900/40"
                            title="Vérifier intégrité SHA-256"
                          >
                            <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                          </button>
                        </>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => deleteMut.mutate(v.id)}
                      aria-label={`Supprimer ${v.seal_code}`}
                      className="rounded p-1.5 text-slate-500 hover:bg-slate-800 hover:text-rose-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Loader2,
  Mic,
  Play,
  Plus,
  Radio,
  Trash2,
  Upload,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { formatRelativeTime } from "../../utils/safe";

const SUPPORTED_LANG_ORDER = ["fr", "en", "ar", "am", "so"] as const;

export function AudioTranscriberPanel() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const analystRole = useDeskStore((s) => s.analystRole);
  const chiefPinRequired = useDeskStore((s) => s.chiefPinRequired);
  const queryClient = useQueryClient();

  // Formulaire import audio manuel
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [language, setLanguage] = useState("fr");
  const [category, setCategory] = useState("Djibouti");

  // Formulaire ajout flux radio/TV
  const [streamName, setStreamName] = useState("");
  const [streamUrl, setStreamUrl] = useState("");
  const [streamLang, setStreamLang] = useState("fr");
  const [streamCategory, setStreamCategory] = useState("Djibouti");
  const [streamDuration, setStreamDuration] = useState(180);

  const statusQuery = useQuery({
    queryKey: ["audio-status"],
    queryFn: () => api.getAudioStatus(),
  });
  const jobsQuery = useQuery({
    queryKey: ["audio-jobs"],
    queryFn: () => api.getAudioJobs(30),
  });
  const streamsQuery = useQuery({
    queryKey: ["audio-streams"],
    queryFn: () => api.getAudioStreams(),
  });

  const uploadMut = useMutation({
    mutationFn: () => {
      const fd = new FormData();
      if (audioFile) fd.append("file", audioFile);
      fd.append("title", title.trim());
      fd.append("language", language);
      fd.append("category", category.trim() || "Djibouti");
      return api.uploadAudioFile(fd);
    },
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["audio-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      setAudioFile(null);
      setTitle("");
      pushToast(`Transcription terminée (${res.duration_sec}s) et ingérée dans le Desk.`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const createStreamMut = useMutation({
    mutationFn: () =>
      api.createAudioStream({
        name: streamName.trim(),
        stream_url: streamUrl.trim(),
        language: streamLang,
        category: streamCategory.trim() || "Djibouti",
        duration_sec: streamDuration,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["audio-streams"] });
      setStreamName("");
      setStreamUrl("");
      pushToast(`Flux radio/TV « ${res.name} » ajouté.`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteStreamMut = useMutation({
    mutationFn: (id: number) => api.deleteAudioStream(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["audio-streams"] });
      pushToast("Flux radio/TV supprimé.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const captureStreamMut = useMutation({
    mutationFn: (id: number) => api.captureAudioStream(id),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["audio-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["audio-streams"] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      pushToast(`Capture radio transcrite (${res.duration_sec}s) et ajoutée au Desk.`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const st = statusQuery.data;
  const jobs = jobsQuery.data ?? [];
  const streams = streamsQuery.data ?? [];
  const selectedLangInfo = st?.languages?.[language];
  const isChiefLocked = chiefPinRequired && analystRole !== "chief";

  return (
    <div className="space-y-5">
      {/* Statut moteur Whisper CPU + Matrice linguistique honnête */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-bold text-white flex items-center gap-2">
              <Mic className="h-4 w-4 text-orange-400" aria-hidden="true" />
              Transcription Audio / Radio / TV locale — Whisper CPU (int8)
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              100 % souverain sur CPU (Silero VAD, file sérialisée 1 tâche à la fois, limite {st?.max_upload_mb ?? 50} Mo). Les transcriptions sont automatiquement indexées (NER, Géoloc, FTS5, Règles SDAT).
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 font-bold border ${
                st?.ready
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  : "border-amber-500/40 bg-amber-500/15 text-amber-200"
              }`}
            >
              {st?.ready ? (
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              {st?.mode === "http_service"
                ? `Micro-service HTTP (${st.model})`
                : st?.mode === "embedded_cpu"
                  ? `Moteur local CPU (${st.model} int8)`
                  : "faster-whisper non installé"}
            </span>
            <span
              className={`rounded-full px-2 py-0.5 font-semibold border ${
                st?.ffmpeg_installed
                  ? "border-slate-700 bg-slate-950 text-slate-300"
                  : "border-rose-500/30 bg-rose-950/30 text-rose-300"
              }`}
            >
              FFmpeg : {st?.ffmpeg_installed ? "OK" : "Absent"}
            </span>
            <span
              className={`rounded-full px-2 py-0.5 font-semibold border ${
                st?.ytdlp_installed
                  ? "border-slate-700 bg-slate-950 text-slate-300"
                  : "border-slate-800 bg-slate-950 text-slate-500"
              }`}
            >
              yt-dlp : {st?.ytdlp_installed ? "OK" : "Optionnel"}
            </span>
          </div>
        </div>

        {st && !st.ready && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-950/20 px-3 py-2 text-xs text-amber-200">
            Pour activer la transcription locale sur votre tour Windows CPU : exécutez{" "}
            <code className="rounded bg-slate-950 px-1.5 py-0.5 font-mono text-[11px] text-amber-100">
              pip install faster-whisper
            </code>{" "}
            dans le venv (ou configurez <code className="font-mono text-[11px]">AUDIO_TRANSCRIBER_URL</code> vers le micro-service isolé).
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2 text-[11px]">
          <div className="rounded-lg border border-emerald-500/20 bg-emerald-950/15 px-3 py-2 text-emerald-200">
            <strong>FR / EN :</strong> Très bonne qualité (`small` int8 CPU).
          </div>
          <div className="rounded-lg border border-sky-500/20 bg-sky-950/15 px-3 py-2 text-sky-200">
            <strong>AR (MSA) :</strong> Correcte sur journaux TV/radio (plus fragile sur dialectes rapides).
          </div>
          <div className="rounded-lg border border-amber-500/25 bg-amber-950/20 px-3 py-2 text-amber-200">
            <strong>AM / SO :</strong> Qualité moyenne (`medium` conseillé) — relecture humaine obligatoire.
          </div>
        </div>

        <div className="rounded-lg border border-rose-500/30 bg-rose-950/20 px-3 py-1.5 text-[11px] text-rose-200 flex items-center gap-2">
          <AlertTriangle className="h-3.5 w-3.5 text-rose-400 shrink-0" aria-hidden="true" />
          <span>
            <strong>Afar (aa) non pris en charge par Whisper :</strong> toute requête en afar est explicitement refusée (HTTP 400) afin d&apos;éviter des transcriptions hallucinatoires.
          </span>
        </div>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* SECTION 1 : UPLOAD MANUEL AUDIO / EXTRAIT RADIO-TV */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <Upload className="h-4 w-4 text-sky-400" aria-hidden="true" />
            Importer un extrait audio / vidéo (RTD, RFI, BBC, VOA...)
          </h3>
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (audioFile) uploadMut.mutate();
            }}
          >
            <div>
              <label htmlFor="audio-upload-file" className="block text-xs font-semibold text-slate-300 mb-1">
                Fichier audio/vidéo (MP3, WAV, M4A, OGG, WEBM, MP4 — max {st?.max_upload_mb ?? 50} Mo) *
              </label>
              <input
                id="audio-upload-file"
                type="file"
                required
                accept=".mp3,.wav,.m4a,.ogg,.webm,.mp4,.flac,.aac"
                onChange={(e) => setAudioFile(e.target.files?.[0] || null)}
                className="block w-full text-xs text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-orange-600 file:px-3 py-1 file:py-2 file:text-xs file:font-semibold file:text-white hover:file:bg-orange-500"
              />
            </div>

            <div>
              <label htmlFor="audio-upload-title" className="block text-xs font-semibold text-slate-300 mb-1">
                Titre de la dépêche transcrite
              </label>
              <input
                id="audio-upload-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="ex: Journal RTD 20h — Déclaration port de Doraleh"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label htmlFor="audio-upload-lang" className="block text-xs font-semibold text-slate-300 mb-1">
                  Langue parlée *
                </label>
                <select
                  id="audio-upload-lang"
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-100"
                >
                  {SUPPORTED_LANG_ORDER.map((code) => {
                    const info = st?.languages?.[code];
                    return (
                      <option key={code} value={code}>
                        {code.toUpperCase()} — {info ? `${info.label} (${info.quality})` : code}
                      </option>
                    );
                  })}
                  <option value="aa" disabled>
                    AA — Afar (Non supporté par Whisper)
                  </option>
                </select>
              </div>
              <div>
                <label htmlFor="audio-upload-cat" className="block text-xs font-semibold text-slate-300 mb-1">
                  Théâtre / Catégorie
                </label>
                <input
                  id="audio-upload-cat"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  placeholder="Djibouti"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                />
              </div>
            </div>

            {selectedLangInfo?.warning && (
              <p className="rounded-lg border border-amber-500/30 bg-amber-950/20 px-2.5 py-1.5 text-[11px] text-amber-200">
                {selectedLangInfo.warning}
              </p>
            )}

            <button
              type="submit"
              disabled={!audioFile || uploadMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-orange-600 px-4 py-2 text-xs font-semibold text-white hover:bg-orange-500 disabled:opacity-50"
            >
              {uploadMut.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Mic className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>{uploadMut.isPending ? "Transcription CPU en cours..." : "Transcrire et ingérer sur le Desk"}</span>
            </button>
          </form>
        </section>

        {/* SECTION 2 : FLUX RADIO / TV CONFIGURÉS (CHEF DE SERVICE + ANTI-SSRF) */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Radio className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              Flux Radio / TV en direct (capture bornée FFmpeg)
            </h3>
            {isChiefLocked && (
              <span className="rounded bg-amber-500/15 border border-amber-500/40 px-2 py-0.5 text-[10px] font-bold text-amber-300">
                Mode Chef requis
              </span>
            )}
          </div>
          <p className="text-[11px] text-slate-400">
            Capture bornée (10s à 900s max) protégée par liste blanche FFmpeg (<code className="font-mono">http,https,tcp,tls</code>) et validation Anti-SSRF.
          </p>

          <form
            className="space-y-2.5 border-b border-slate-800 pb-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (streamName.trim() && streamUrl.trim()) createStreamMut.mutate();
            }}
          >
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                value={streamName}
                onChange={(e) => setStreamName(e.target.value)}
                placeholder="Nom (ex: RFI Afrique)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
              <input
                required
                type="url"
                value={streamUrl}
                onChange={(e) => setStreamUrl(e.target.value)}
                placeholder="https://stream.exemple.org/live.mp3"
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <select
                aria-label="Langue du flux radio"
                value={streamLang}
                onChange={(e) => setStreamLang(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-100"
              >
                <option value="fr">FR (Français)</option>
                <option value="en">EN (Anglais)</option>
                <option value="ar">AR (Arabe MSA)</option>
                <option value="am">AM (Amharique)</option>
                <option value="so">SO (Somali)</option>
              </select>
              <input
                value={streamCategory}
                onChange={(e) => setStreamCategory(e.target.value)}
                placeholder="Théâtre"
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
              <input
                type="number"
                min={10}
                max={900}
                value={streamDuration}
                onChange={(e) => setStreamDuration(Number(e.target.value) || 180)}
                title="Durée de capture en secondes (10 à 900)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <button
              type="submit"
              disabled={createStreamMut.isPending || isChiefLocked}
              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Ajouter le flux radio/TV
            </button>
          </form>

          {streams.length === 0 ? (
            <p className="text-xs italic text-slate-500">Aucun flux radio/TV configuré pour le moment.</p>
          ) : (
            <ul className="space-y-2 max-h-56 overflow-y-auto">
              {streams.map((s) => (
                <li
                  key={s.id}
                  className="rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-bold text-slate-100 truncate">
                      {s.name}{" "}
                      <span className="rounded bg-slate-800 px-1.5 py-0.2 text-[10px] font-semibold text-orange-300 uppercase">
                        {s.language}
                      </span>{" "}
                      <span className="text-[10px] text-slate-400">({s.duration_sec}s)</span>
                    </div>
                    <div className="text-[10px] text-slate-500 truncate">{s.stream_url}</div>
                    {s.last_error && <div className="text-[10px] text-rose-400 truncate">{s.last_error}</div>}
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      disabled={captureStreamMut.isPending || isChiefLocked}
                      onClick={() => captureStreamMut.mutate(s.id)}
                      title="Capturer et transcrire cet extrait radio"
                      className="inline-flex items-center gap-1 rounded-md bg-sky-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
                    >
                      <Play className="h-3 w-3" aria-hidden="true" />
                      Capturer
                    </button>
                    <button
                      type="button"
                      disabled={deleteStreamMut.isPending || isChiefLocked}
                      onClick={() => deleteStreamMut.mutate(s.id)}
                      aria-label={`Supprimer ${s.name}`}
                      className="rounded-md border border-rose-500/30 p-1 text-rose-400 hover:bg-rose-500/20 disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {/* SECTION 3 : HISTORIQUE DES TRANSCRIPTIONS */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/75 overflow-x-auto">
        <div className="border-b border-slate-800 px-4 py-2.5 flex items-center justify-between">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
            Historique des transcriptions audio ({jobs.length})
          </h3>
        </div>
        {jobs.length === 0 ? (
          <p className="px-4 py-6 text-xs text-slate-500 text-center">
            Aucune transcription enregistrée. Importez un extrait audio ci-dessus ou utilisez le bouton sur une vidéo YouTube sans sous-titres.
          </p>
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-2.5">Titre &amp; Aperçu</th>
                <th scope="col" className="px-3 py-2.5">Mode</th>
                <th scope="col" className="px-3 py-2.5">Langue</th>
                <th scope="col" className="px-3 py-2.5">Statut</th>
                <th scope="col" className="px-3 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {jobs.map((job) => (
                <tr key={job.id}>
                  <td className="px-4 py-2.5 max-w-md">
                    <div className="font-semibold text-slate-100 truncate">{job.title}</div>
                    {job.transcript_preview && (
                      <div className="text-[11px] text-slate-400 truncate">{job.transcript_preview}</div>
                    )}
                    {job.quality_warning && (
                      <div className="text-[10px] text-amber-300 mt-0.5">{job.quality_warning}</div>
                    )}
                    {job.error_msg && <div className="text-[10px] text-rose-400 mt-0.5">{job.error_msg}</div>}
                  </td>
                  <td className="px-3 py-2.5 text-[11px] text-slate-300 uppercase">{job.source_mode}</td>
                  <td className="px-3 py-2.5">
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold uppercase text-orange-300">
                      {job.language}
                    </span>
                  </td>
                  <td className="px-3 py-2.5">
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                        job.status === "completed"
                          ? "bg-emerald-500/20 text-emerald-300"
                          : job.status === "failed"
                            ? "bg-rose-500/20 text-rose-300"
                            : "bg-sky-500/20 text-sky-300"
                      }`}
                    >
                      {job.status}
                      {job.duration_sec ? ` • ${Math.round(job.duration_sec)}s` : ""}
                    </span>
                    <div className="text-[10px] text-slate-500 mt-0.5">{formatRelativeTime(job.created_at)}</div>
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    {job.article_id ? (
                      <button
                        type="button"
                        onClick={() => {
                          selectArticle(job.article_id!);
                          setActiveSection("desk");
                        }}
                        className="inline-flex items-center gap-1 rounded-lg bg-sky-600/80 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-sky-500"
                      >
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        Ouvrir
                      </button>
                    ) : (
                      <span className="text-[11px] text-slate-500">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

import { useRef, useState } from "react";
import {
  AlertTriangle,
  Archive,
  CheckCircle2,
  CloudSun,
  Compass,
  Crop,
  ExternalLink,
  Eye,
  FileSearch,
  FolderPlus,
  Loader2,
  Mic,
  ScanText,
  ShieldCheck,
  Sliders,
  Sparkles,
  Volume2,
  X,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { MediaVerificationDetail, WeatherChronoResponse } from "../../types/api";
import { getCleanArticleUrl } from "../../utils/safe";

interface RoiBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export function RoiCropWorkbench({
  detail,
  frameIndex,
  onSelectFrame,
  onResultReady,
}: {
  detail: MediaVerificationDetail;
  frameIndex: number;
  onSelectFrame: (idx: number) => void;
  onResultReady: (updated: MediaVerificationDetail, newRoiKey: string) => void;
}) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null);
  const [roi, setRoi] = useState<RoiBox | null>(null);
  const [roiLabel, setRoiLabel] = useState("");

  const activeAsset =
    detail.media_type === "video"
      ? detail.keyframes.find((k) => k.index === frameIndex)?.filename || detail.keyframes[0]?.filename || detail.main_asset
      : detail.main_asset;
  const assetUrl = `/api/verify/${detail.id}/asset/${activeAsset}`;

  const roiMut = useMutation({
    mutationFn: () => {
      if (!roi) throw new Error("Tracez d'abord un rectangle sur l'image.");
      return api.runVerifyReverseSearchRoi(detail.id, {
        keyframe_index: detail.media_type === "video" ? frameIndex : 0,
        x: roi.x,
        y: roi.y,
        w: roi.w,
        h: roi.h,
        label: roiLabel.trim() || undefined,
      });
    },
    onSuccess: (updated) => {
      qc.setQueryData(["verify-detail", updated.id], updated);
      qc.invalidateQueries({ queryKey: ["verify-history"] });
      const roiKeys = Object.keys(updated.reverse_results || {}).filter((k) => k.startsWith("roi_"));
      const newest = roiKeys[roiKeys.length - 1] || "0";
      setRoi(null);
      setRoiLabel("");
      onResultReady(updated, newest);
      pushToast("Recherche inversée + OCR sur la zone ROI terminée.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const getRelativePos = (clientX: number, clientY: number) => {
    const el = containerRef.current;
    if (!el) return { x: 0, y: 0 };
    const rect = el.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
    const y = Math.max(0, Math.min(1, (clientY - rect.top) / Math.max(1, rect.height)));
    return { x, y };
  };

  return (
    <div className="rounded-xl border border-cyan-500/30 bg-slate-900/80 p-3.5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300 flex items-center gap-1.5">
            <Crop className="h-3.5 w-3.5" aria-hidden="true" />
            Sélection de Zone Précise (Crop ROI Anti-Bandeaux)
          </h4>
          <p className="text-[11px] text-slate-400">
            Maintenez le clic gauche et tracez un rectangle sur <strong>un visage, véhicule, écusson, plaque ou bâtiment</strong> pour cibler TinEye, Yandex, Google Lens &amp; OCR uniquement sur ce détail.
          </p>
        </div>
        {detail.media_type === "video" && detail.keyframes.length > 1 && (
          <select
            aria-label="Plan clé à recadrer"
            value={frameIndex}
            onChange={(e) => {
              onSelectFrame(Number(e.target.value));
              setRoi(null);
            }}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-200"
          >
            {detail.keyframes.map((kf) => (
              <option key={kf.index} value={kf.index}>
                Plan #{kf.index + 1} {kf.approx_sec !== null ? `(~${kf.approx_sec}s)` : ""} {kf.is_recommended ? "★" : ""}
              </option>
            ))}
          </select>
        )}
      </div>

      <div className="flex justify-center bg-black/90 rounded-lg border border-slate-800 p-2 overflow-hidden">
        <div
          ref={containerRef}
          onMouseDown={(e) => {
            e.preventDefault();
            const pt = getRelativePos(e.clientX, e.clientY);
            setDragStart(pt);
            setRoi({ x: pt.x, y: pt.y, w: 0.01, h: 0.01 });
          }}
          onMouseMove={(e) => {
            if (!dragStart) return;
            const pt = getRelativePos(e.clientX, e.clientY);
            const x = Math.min(dragStart.x, pt.x);
            const y = Math.min(dragStart.y, pt.y);
            const w = Math.abs(pt.x - dragStart.x);
            const h = Math.abs(pt.y - dragStart.y);
            setRoi({ x, y, w, h });
          }}
          onMouseUp={() => {
            setDragStart(null);
            if (roi && (roi.w < 0.03 || roi.h < 0.03)) setRoi(null);
          }}
          onMouseLeave={() => {
            if (dragStart) {
              setDragStart(null);
              if (roi && (roi.w < 0.03 || roi.h < 0.03)) setRoi(null);
            }
          }}
          className="relative inline-block select-none cursor-crosshair max-w-full"
        >
          <img
            src={assetUrl}
            alt="Zone de recadrage ROI"
            draggable={false}
            className="max-h-80 w-auto block pointer-events-none select-none rounded"
          />
          {roi && (
            <div
              style={{
                left: `${roi.x * 100}%`,
                top: `${roi.y * 100}%`,
                width: `${roi.w * 100}%`,
                height: `${roi.h * 100}%`,
              }}
              className="absolute border-2 border-dashed border-cyan-400 bg-cyan-400/20 pointer-events-none shadow-[0_0_0_9999px_rgba(0,0,0,0.45)]"
            >
              <span className="absolute -top-5 left-0 rounded bg-cyan-600 px-1.5 py-0.5 text-[9px] font-mono font-bold text-white whitespace-nowrap">
                {Math.round(roi.w * 100)}% × {Math.round(roi.h * 100)}%
              </span>
            </div>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          value={roiLabel}
          onChange={(e) => setRoiLabel(e.target.value)}
          placeholder="Étiquette de la zone (ex: Écusson, Visage, Panneau, Véhicule)..."
          className="flex-1 min-w-[200px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white placeholder:text-slate-500"
        />
        <button
          type="button"
          disabled={!roi || roiMut.isPending}
          onClick={() => roiMut.mutate()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-cyan-500 disabled:opacity-45"
        >
          {roiMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
          <span>{roiMut.isPending ? "Recherche zone..." : "Chercher cette zone (TinEye/Yandex/Lens)"}</span>
        </button>
        {roi && (
          <button
            type="button"
            onClick={() => setRoi(null)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
          >
            <X className="h-3.5 w-3.5" /> Effacer
          </button>
        )}
      </div>

      {detail.forensics.auto_crop?.trimmed && (
        <div className="text-[10.5px] text-emerald-300 bg-emerald-950/30 border border-emerald-500/30 rounded-lg px-2.5 py-1.5">
          ✓ <strong>Auto-Crop anti-bandeaux activé</strong> : marges noires/blanches supprimées automatiquement ({detail.forensics.auto_crop.orig_size?.join("×")} → {detail.forensics.auto_crop.cropped_size?.join("×")}) avant la recherche inversée.
        </div>
      )}
    </div>
  );
}

export function VisualForensicsLab({
  detail,
  frameIndex,
}: {
  detail: MediaVerificationDetail;
  frameIndex: number;
}) {
  const [elaQuality, setElaQuality] = useState(90);
  const [elaScale, setElaScale] = useState(18);
  const [activeLens, setActiveLens] = useState<"ela" | "noise" | "clones" | "dqt" | "audio_spec">(
    detail.media_type === "video" ? "audio_spec" : "ela"
  );

  const origAssetName =
    detail.media_type === "video"
      ? detail.keyframes.find((k) => k.index === frameIndex)?.filename || detail.main_asset
      : detail.main_asset;
  const customElaUrl = `/api/verify/${detail.id}/ela-custom?quality=${elaQuality}&scale=${elaScale}&keyframe_index=${detail.media_type === "video" ? frameIndex : 0}`;
  const dqt = detail.forensics.dqt_fft;
  const cloneRep = detail.forensics.clone_report;
  const elaStats = detail.forensics.ela_stats;
  const deepProbe = detail.forensics.video_container?.deep_probe;

  return (
    <div className="rounded-xl border border-amber-500/30 bg-slate-900/80 p-4 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-extrabold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
          <Sliders className="h-4 w-4" aria-hidden="true" />
          Labo Forensique Visuel Pro (100 % Local CPU — Style Forensically / InVID)
        </h3>
        <div className="flex flex-wrap gap-1">
          {[
            { id: "ela", label: "ELA Réglable" },
            ...(detail.forensics.noise_asset ? [{ id: "noise", label: "Bruit Capteur (Noise)" }] : []),
            ...(detail.media_type === "image" ? [{ id: "clones", label: `Clones Copy-Move${cloneRep?.suspicious ? " ⚠" : ""}` }] : []),
            ...(detail.media_type === "image" ? [{ id: "dqt", label: "Tables JPEG (DQT) & FFT" }] : []),
            ...(detail.media_type === "video" ? [{ id: "audio_spec", label: "Spectrogramme & ffprobe" }] : []),
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveLens(tab.id as typeof activeLens)}
              className={`rounded-lg px-2.5 py-1 text-[11px] font-bold transition-colors ${
                activeLens === tab.id
                  ? "bg-amber-600 text-white"
                  : "border border-slate-700 bg-slate-950 text-slate-300 hover:bg-slate-800"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {activeLens === "ela" && (
        <div className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-lg border border-slate-800 bg-slate-950/75 p-3 text-xs">
            <label className="space-y-1">
              <div className="flex justify-between text-[11px] text-slate-300">
                <span>Qualité JPEG de recompression</span>
                <strong className="font-mono text-amber-300">{elaQuality}%</strong>
              </div>
              <input
                type="range"
                min={60}
                max={96}
                step={2}
                value={elaQuality}
                onChange={(e) => setElaQuality(Number(e.target.value))}
                className="w-full accent-amber-500"
              />
            </label>
            <label className="space-y-1">
              <div className="flex justify-between text-[11px] text-slate-300">
                <span>Amplification visuelle (Échelle)</span>
                <strong className="font-mono text-amber-300">×{elaScale}</strong>
              </div>
              <input
                type="range"
                min={6}
                max={40}
                step={2}
                value={elaScale}
                onChange={(e) => setElaScale(Number(e.target.value))}
                className="w-full accent-amber-500"
              />
            </label>
          </div>

          {elaStats && (
            <div
              className={`rounded-lg border px-3 py-2 text-xs ${
                elaStats.anomaly_score >= 65
                  ? "border-rose-500/50 bg-rose-950/35 text-rose-200"
                  : "border-slate-800 bg-slate-950/60 text-slate-300"
              }`}
            >
              Score d&apos;anomalie ELA automatique : <strong>{elaStats.anomaly_score}/100</strong> — {elaStats.verdict}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div className="rounded-lg border border-slate-800 bg-black p-2">
              <div className="text-[10px] text-slate-400 mb-1">Original ({detail.media_type === "video" ? `Plan #${frameIndex + 1}` : "Image"})</div>
              <img
                src={`/api/verify/${detail.id}/asset/${origAssetName}`}
                alt="Original"
                className="w-full max-h-72 object-contain mx-auto"
              />
            </div>
            <div className="rounded-lg border border-amber-500/35 bg-black p-2">
              <div className="text-[10px] text-amber-300 mb-1 flex items-center gap-1">
                <Eye className="h-3 w-3" /> Carte ELA Temps Réel (Q={elaQuality}, ×{elaScale})
              </div>
              <img src={customElaUrl} alt="Carte ELA personnalisée" className="w-full max-h-72 object-contain mx-auto" />
            </div>
          </div>
        </div>
      )}

      {activeLens === "noise" && detail.forensics.noise_asset && (
        <div className="space-y-2">
          <p className="text-[11px] text-slate-300">
            La <strong>Carte de Bruit Capteur (Noise Residual)</strong> isole le grain microscopique de l&apos;appareil photo : une zone copiée d&apos;une autre image ou lissée par IA montre un grain différent du fond.
          </p>
          <img
            src={`/api/verify/${detail.id}/asset/${detail.forensics.noise_asset}`}
            alt="Carte de bruit capteur"
            className="w-full max-h-80 object-contain rounded-lg bg-black border border-slate-800"
          />
        </div>
      )}

      {activeLens === "clones" && (
        <div className="space-y-2.5">
          <div
            className={`rounded-lg border p-3 text-xs font-semibold ${
              cloneRep?.suspicious
                ? "border-rose-500/50 bg-rose-950/40 text-rose-100"
                : "border-emerald-500/40 bg-emerald-950/30 text-emerald-200"
            }`}
          >
            {cloneRep?.summary || "Analyse Copy-Move non disponible pour ce fichier."}
          </div>
          {detail.forensics.clones_asset && (
            <img
              src={`/api/verify/${detail.id}/asset/${detail.forensics.clones_asset}`}
              alt="Détection de clones Copy-Move"
              className="w-full max-h-80 object-contain rounded-lg bg-black border border-rose-500/40"
            />
          )}
        </div>
      )}

      {activeLens === "dqt" && dqt && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-1.5">
            <div className="font-bold text-amber-300">Tables de Quantisation JPEG (DQT — Résistant sans EXIF)</div>
            <div>Format JPEG : <strong>{dqt.is_jpeg ? "Oui" : "Non"}</strong></div>
            {dqt.estimated_quality !== null && (
              <div>Qualité estimée : <strong className="font-mono text-cyan-300">~{dqt.estimated_quality}%</strong></div>
            )}
            <div>Empreinte plateforme : <strong className="text-white">{dqt.platform_signature}</strong></div>
            {dqt.luma_table_head && dqt.luma_table_head.length > 0 && (
              <div className="text-[10px] font-mono text-slate-400">
                Table Luminance [0..15] : [{dqt.luma_table_head.join(", ")}]
              </div>
            )}
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-1.5">
            <div className="font-bold text-cyan-300">Spectre Haute Fréquence (FFT 2D — Indice IA / Lissage)</div>
            <div>Énergie hautes fréquences : <strong className="font-mono">{dqt.fft_hf_ratio ?? "—"}%</strong></div>
            <div className="text-slate-300">{dqt.fft_note || "Non calculé."}</div>
          </div>
        </div>
      )}

      {activeLens === "audio_spec" && detail.media_type === "video" && (
        <div className="space-y-3">
          {detail.forensics.spectrogram_asset ? (
            <div className="space-y-1.5">
              <div className="text-xs font-bold text-cyan-300 flex items-center gap-1.5">
                <Volume2 className="h-3.5 w-3.5" /> Spectrogramme Audio Anti-Montage / Splicing (FFmpeg Log Scale)
              </div>
              <img
                src={`/api/verify/${detail.id}/asset/${detail.forensics.spectrogram_asset}`}
                alt="Spectrogramme audio"
                className="w-full max-h-64 object-contain rounded-lg bg-black border border-slate-800"
              />
              <p className="text-[10.5px] text-slate-400">
                Repérez les <strong>coupures verticales franches</strong> dans le bruit de fond (collage/doublage audio) ou les <strong>plafonds nets à 8–11 kHz</strong> typiques de certaines voix IA.
              </p>
            </div>
          ) : (
            <div className="text-xs text-slate-400">Aucune piste audio détectée dans ce fichier vidéo (pas de spectrogramme).</div>
          )}

          {deepProbe && (
            <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-[11px] space-y-1.5">
              <div className="font-bold text-amber-300 uppercase">
                Audit Technique Conteneur ({deepProbe.probe_tool})
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-slate-300">
                <div>Codec Vidéo : <strong>{deepProbe.video_codec || "—"}</strong> {deepProbe.video_profile && `(${deepProbe.video_profile})`}</div>
                <div>Cadence : <strong>{deepProbe.fps || "—"}</strong></div>
                <div>Débit : <strong>{deepProbe.bit_rate_kbps ? `${deepProbe.bit_rate_kbps} kb/s` : "—"}</strong></div>
                <div>Audio : <strong>{deepProbe.has_audio ? `${deepProbe.audio_codec} · ${deepProbe.audio_sample_rate || "?"} Hz` : "Aucun"}</strong></div>
              </div>
              {deepProbe.editing_flags.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {deepProbe.editing_flags.map((fl, idx) => (
                    <span key={idx} className="rounded border border-amber-500/40 bg-amber-950/40 px-2 py-0.5 text-[10px] font-bold text-amber-200">
                      ⚠ {fl}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function OcrAndAudioPanel({
  detail,
  frameIndex,
}: {
  detail: MediaVerificationDetail;
  frameIndex: number;
}) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();
  const [audioLang, setAudioLang] = useState("fr");

  const ocrMut = useMutation({
    mutationFn: (allFrames: boolean) =>
      api.runVerifyOcr(detail.id, { keyframe_index: frameIndex, all_keyframes: allFrames }),
    onSuccess: (updated) => {
      qc.setQueryData(["verify-detail", updated.id], updated);
      pushToast("Extraction OCR multilingue terminée.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const transcribeMut = useMutation({
    mutationFn: () => api.runVerifyTranscribe(detail.id, audioLang),
    onSuccess: (updated) => {
      qc.setQueryData(["verify-detail", updated.id], updated);
      const st = updated.forensics.audio_transcript?.status;
      pushToast(
        st === "ok"
          ? "Transcription audio Whisper terminée."
          : "Piste audio extraite (module Whisper local non activé sur ce poste).",
        st === "ok" ? "success" : "warning"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const ocr = detail.forensics.ocr;
  const tr = detail.forensics.audio_transcript;

  return (
    <div className="space-y-4">
      {/* Bloc OCR Multilingue */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300 flex items-center gap-1.5">
              <ScanText className="h-4 w-4" aria-hidden="true" />
              OCR Multilingue Local (Panneaux, Bandeaux TV, Filigranes, Plaques)
            </h3>
            <p className="text-[11px] text-slate-400">
              Moteur actif : <strong>{ocr?.engine || "CPU local"}</strong> {ocr?.scope ? `· Portée : ${ocr.scope}` : ""}
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              disabled={ocrMut.isPending}
              onClick={() => ocrMut.mutate(false)}
              className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-950/40 px-2.5 py-1.5 text-[11px] font-bold text-cyan-200 hover:bg-cyan-900/50 disabled:opacity-50"
            >
              {ocrMut.isPending ? <Loader2 className="h-3 w-3 animate-spin" /> : <FileSearch className="h-3 w-3" />}
              Lire {detail.media_type === "video" ? `le plan #${frameIndex + 1}` : "l'image"}
            </button>
            {detail.media_type === "video" && (
              <button
                type="button"
                disabled={ocrMut.isPending}
                onClick={() => ocrMut.mutate(true)}
                className="inline-flex items-center gap-1 rounded-lg bg-cyan-600 px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                Lire tous les plans ({detail.keyframes.length})
              </button>
            )}
          </div>
        </div>

        {!ocr || !ocr.raw_text ? (
          <p className="text-xs text-slate-400">
            Aucun texte lisible détecté sur ce plan. Pour une vidéo, cliquez sur <strong>« Lire tous les plans »</strong> ou utilisez le <strong>Crop ROI</strong> sur un panneau précis.
          </p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-1.5">
              <div className="text-[10px] font-bold uppercase text-slate-400">Texte brut extrait à l&apos;écran</div>
              <pre className="whitespace-pre-wrap font-mono text-[11px] text-slate-100 max-h-48 overflow-y-auto">{ocr.raw_text}</pre>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-2">
              <div className="text-[10px] font-bold uppercase text-emerald-300">Traduction FR &amp; Indices OSINT extraits</div>
              {ocr.translated_fr ? (
                <p className="text-[11px] text-emerald-100 whitespace-pre-wrap">{ocr.translated_fr}</p>
              ) : (
                <p className="text-[11px] text-slate-400">Texte déjà en français ou aucune traduction nécessaire.</p>
              )}
              <div className="flex flex-wrap gap-1.5 pt-1">
                {ocr.dates_found.map((d, i) => (
                  <span key={`d-${i}`} className="rounded bg-rose-500/20 border border-rose-500/40 px-1.5 py-0.5 font-mono text-[10px] font-bold text-rose-200">
                    Date : {d}
                  </span>
                ))}
                {ocr.handles_found.map((h, i) => (
                  <span key={`h-${i}`} className="rounded bg-sky-500/20 border border-sky-500/40 px-1.5 py-0.5 font-mono text-[10px] text-sky-200">
                    {h}
                  </span>
                ))}
                {ocr.iocs.map((ic, i) => (
                  <span key={`ioc-${i}`} className="rounded bg-amber-500/20 border border-amber-500/40 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                    {ic.ioc_type}: {ic.value_defanged}
                  </span>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Bloc Audio Whisper (Vidéo uniquement) */}
      {detail.media_type === "video" && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-xs font-extrabold uppercase tracking-wider text-purple-300 flex items-center gap-1.5">
                <Mic className="h-4 w-4" aria-hidden="true" />
                Extraction &amp; Transcription Audio Vidéo (Whisper CPU)
              </h3>
              <p className="text-[11px] text-slate-400">
                Vérifiez si les voix parlent d&apos;une autre ville, d&apos;un autre pays ou d&apos;une autre année (détection des faux doublages).
              </p>
            </div>
            <div className="flex items-center gap-2">
              <select
                aria-label="Langue audio"
                value={audioLang}
                onChange={(e) => setAudioLang(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
              >
                <option value="fr">Français (FR)</option>
                <option value="ar">Arabe (AR)</option>
                <option value="en">Anglais (EN)</option>
                <option value="so">Somali (SO)</option>
                <option value="am">Amharique (AM)</option>
              </select>
              <button
                type="button"
                disabled={transcribeMut.isPending}
                onClick={() => transcribeMut.mutate()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-purple-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-purple-500 disabled:opacity-50"
              >
                {transcribeMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Mic className="h-3.5 w-3.5" />}
                <span>{transcribeMut.isPending ? "Transcription..." : "Transcrire l'audio"}</span>
              </button>
            </div>
          </div>

          {tr && (
            <div className="space-y-2.5">
              {tr.audio_asset && (
                <audio controls src={`/api/verify/${detail.id}/asset/${tr.audio_asset}`} className="w-full h-9" />
              )}
              {tr.status === "ok" ? (
                <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-xs space-y-2">
                  <div className="text-[10px] text-purple-300 font-bold">
                    Transcription ({tr.language_label}{tr.duration_sec ? ` · ${tr.duration_sec}s` : ""})
                  </div>
                  <p className="text-slate-100 whitespace-pre-wrap">{tr.transcript || "(Silence / aucune parole détectée)"}</p>
                  {tr.translated_fr && (
                    <div className="border-t border-slate-800 pt-2 text-emerald-200">
                      <span className="font-bold">Traduction FR : </span>
                      {tr.translated_fr}
                    </div>
                  )}
                </div>
              ) : (
                <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200">
                  <strong>Piste audio extraite et écoutable ci-dessus.</strong> {tr.error || "Activez le profil `--profile audio` dans Docker pour la transcription automatique Whisper."}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function WeatherChronoPanel({ detail }: { detail: MediaVerificationDetail }) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();
  const [city, setCity] = useState(detail.forensics.weather_chrono?.location_name || "Djibouti");
  const [dateStr, setDateStr] = useState(
    detail.forensics.weather_chrono?.date || detail.earliest_date_found || new Date().toISOString().slice(0, 10)
  );
  const [hourLocal, setHourLocal] = useState(detail.forensics.weather_chrono?.hour_local ?? 12);
  const [localRes, setLocalRes] = useState<WeatherChronoResponse | null>(detail.forensics.weather_chrono || null);

  const weatherMut = useMutation({
    mutationFn: () =>
      api.runVerifyWeatherChrono({
        city_query: city.trim(),
        date: dateStr,
        hour_local: hourLocal,
        tz_offset_hours: 3,
        verify_id: detail.id,
      }),
    onSuccess: (res) => {
      setLocalRes(res);
      qc.invalidateQueries({ queryKey: ["verify-detail", detail.id] });
      pushToast(`Météo & ombres solaires vérifiées pour ${res.location_name} (${res.date}).`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const result = localRes || detail.forensics.weather_chrono;

  return (
    <div className="rounded-xl border border-sky-500/35 bg-slate-900/80 p-4 space-y-3.5">
      <div>
        <h3 className="text-xs font-extrabold uppercase tracking-wider text-sky-300 flex items-center gap-1.5">
          <CloudSun className="h-4 w-4" aria-hidden="true" />
          Chronolocalisation Scientifique : Météo Historique (1940–Présent) + Ombres Solaires (0 Clé API)
        </h3>
        <p className="text-[11px] text-slate-400">
          Imparable sur les vidéos inédites : vérifiez la <strong>météo réelle heure par heure</strong> (Open-Meteo Archive) et l&apos;<strong>orientation exacte des ombres</strong> à la date et ville revendiquées.
        </p>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {["Djibouti", "Addis-Abeba", "Sanaa", "Mogadiscio", "Hargeisa", "Aden", "Asmara", "Khartoum"].map((preset) => (
          <button
            key={preset}
            type="button"
            onClick={() => setCity(preset)}
            className="rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10.5px] text-slate-300 hover:border-sky-500 hover:text-white"
          >
            {preset}
          </button>
        ))}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          weatherMut.mutate();
        }}
        className="grid grid-cols-1 sm:grid-cols-4 gap-2.5"
      >
        <input
          type="text"
          value={city}
          onChange={(e) => setCity(e.target.value)}
          placeholder="Ville (ex: Djibouti, Sanaa...)"
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
          required
        />
        <input
          type="date"
          value={dateStr}
          onChange={(e) => setDateStr(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
          required
        />
        <select
          aria-label="Heure locale"
          value={hourLocal}
          onChange={(e) => setHourLocal(Number(e.target.value))}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
        >
          {Array.from({ length: 24 }, (_, h) => (
            <option key={h} value={h}>
              {String(h).padStart(2, "0")}h00 locales (EAT UTC+3)
            </option>
          ))}
        </select>
        <button
          type="submit"
          disabled={weatherMut.isPending}
          className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-50"
        >
          {weatherMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Compass className="h-3.5 w-3.5" />}
          <span>Vérifier Météo &amp; Soleil</span>
        </button>
      </form>

      {result && (
        <div className="space-y-3 pt-1">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div className="rounded-lg border border-slate-800 bg-slate-950/85 p-3 space-y-1">
              <div className="font-bold text-sky-300">Météo Historique — {result.location_name} ({result.date} à {result.hour_local}h)</div>
              {result.weather.available ? (
                <>
                  <div className="text-sm font-extrabold text-white">{result.weather.condition_fr}</div>
                  <div className="text-slate-300">
                    Température : <strong>{result.weather.temperature_c}°C</strong> · Nuages : <strong>{result.weather.cloud_cover_pct}%</strong> · Vent : <strong>{result.weather.wind_kmh} km/h</strong>
                  </div>
                  <div className="text-slate-300">
                    Pluie à cette heure : <strong>{result.weather.precipitation_mm} mm</strong> · Cumul 24h : <strong>{result.weather.daily_rain_sum_mm ?? "—"} mm</strong>
                  </div>
                </>
              ) : (
                <div className="text-amber-300">
                  {result.weather.blocked_by_sovereign_mode
                    ? "Météo externe bloquée (Mode Souverain Strict) — calcul solaire offline disponible ci-contre."
                    : result.weather.error || "Données météo indisponibles pour cette date."}
                </div>
              )}
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-950/85 p-3 space-y-1">
              <div className="font-bold text-amber-300">Position Solaire &amp; Ombres (NOAA 100 % Offline)</div>
              <div className="text-slate-200">
                Soleil : <strong>{result.solar.sun_compass} ({result.solar.solar_azimuth_deg}°)</strong> · Élévation : <strong>{result.solar.solar_elevation_deg}°</strong>
              </div>
              <div className="text-slate-200">
                Ombres vers : <strong className="text-amber-200">{result.solar.shadow_compass} ({result.solar.shadow_azimuth_deg}°)</strong>
                {result.solar.shadow_length_ratio !== null && ` · Ratio longueur ${result.solar.shadow_length_ratio}×`}
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/25 p-3 space-y-1 text-[11px] text-emerald-100">
            <div className="font-bold text-emerald-300">Checklist de Cohérence Terrain</div>
            {result.checklist.map((c, i) => (
              <div key={i} className="flex items-start gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0 mt-0.5" />
                <span>{c}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

export function CaseAndEvidenceBridge({ detail }: { detail: MediaVerificationDetail }) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();
  const [selectedCaseId, setSelectedCaseId] = useState<string>(detail.case_id ? String(detail.case_id) : "");
  const [note, setNote] = useState("");

  const casesQuery = useQuery({
    queryKey: ["cases-list-bridge"],
    queryFn: () => api.getCases(),
    staleTime: 30_000,
  });

  const attachMut = useMutation({
    mutationFn: () => api.attachVerificationToCase(detail.id, Number(selectedCaseId), note.trim()),
    onSuccess: (updated) => {
      qc.setQueryData(["verify-detail", updated.id], updated);
      qc.invalidateQueries({ queryKey: ["verify-history"] });
      qc.invalidateQueries({ queryKey: ["cases"] });
      setNote("");
      pushToast("Vérification rattachée au Dossier d'Enquête SDAT (visible dans sa Timeline).", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const sealMut = useMutation({
    mutationFn: () =>
      api.sealVerificationEvidence(detail.id, selectedCaseId ? Number(selectedCaseId) : undefined, note.trim()),
    onSuccess: (res) => {
      qc.setQueryData(["verify-detail", res.verification.id], res.verification);
      qc.invalidateQueries({ queryKey: ["verify-history"] });
      qc.invalidateQueries({ queryKey: ["cyber-evidence"] });
      pushToast(`Preuve scellée SHA-256 : ${res.seal_code}`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const waybackMut = useMutation({
    mutationFn: () => api.archiveVerificationWayback(detail.id),
    onSuccess: (updated) => {
      qc.setQueryData(["verify-detail", updated.id], updated);
      const st = updated.forensics.wayback_archive?.status;
      pushToast(
        st === "archived"
          ? "Instantané Wayback Machine enregistré !"
          : "Liens d'archivage Wayback & Archive.today prêts.",
        "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const wb = detail.forensics.wayback_archive;
  const archiveLinks = detail.forensics.archive_links;

  return (
    <div className="rounded-xl border border-emerald-500/30 bg-slate-900/80 p-4 space-y-4">
      <h3 className="text-xs font-extrabold uppercase tracking-wider text-emerald-300 flex items-center gap-1.5">
        <ShieldCheck className="h-4 w-4" aria-hidden="true" />
        Passerelle Judiciaire &amp; Enquête SDAT (Dossier, Scellé SHA-256, Wayback Machine)
      </h3>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
        {/* Dossier & Scellé */}
        <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-2.5">
          <div className="font-bold text-slate-200">1. Dossier d&apos;Enquête &amp; Scellement Probatoire SHA-256</div>
          <select
            aria-label="Choisir un dossier d'enquête"
            value={selectedCaseId}
            onChange={(e) => setSelectedCaseId(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-white"
          >
            <option value="">— Sélectionner un Dossier SDAT (facultatif pour scellé) —</option>
            {(casesQuery.data || []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.code_ref} · {c.title}
              </option>
            ))}
          </select>
          <input
            type="text"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Note opérateur (ex: Vidéo virale Facebook du 20/12, origine confirmée 2020)..."
            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-white placeholder:text-slate-500"
          />
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={!selectedCaseId || attachMut.isPending}
              onClick={() => attachMut.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-45"
            >
              {attachMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FolderPlus className="h-3.5 w-3.5" />}
              Rattacher au Dossier
            </button>
            <button
              type="button"
              disabled={sealMut.isPending}
              onClick={() => sealMut.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-500 disabled:opacity-45"
            >
              {sealMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />}
              Sceller Preuve SHA-256
            </button>
          </div>

          {detail.seal_id && detail.seal_code && (
            <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/35 p-2 flex items-center justify-between gap-2 text-[11px]">
              <span className="text-emerald-200 font-bold">✓ Scellé actif : {detail.seal_code}</span>
              <a
                href={`/api/evidence/${detail.seal_id}/certificate`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2 py-0.5 text-[10.5px] font-bold text-white hover:bg-emerald-500"
              >
                Certificat A4 <ExternalLink className="h-3 w-3" />
              </a>
            </div>
          )}
        </div>

        {/* Wayback Machine & Archive.today */}
        <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-2.5">
          <div className="font-bold text-slate-200">2. Figer la Publication Web (Avant Suppression)</div>
          {detail.source_url ? (
            <>
              <p className="text-[11px] text-slate-400 break-all">
                Source : <span className="text-slate-200">{detail.source_url}</span>
              </p>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={waybackMut.isPending}
                  onClick={() => waybackMut.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-amber-500 disabled:opacity-50"
                >
                  {waybackMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Archive className="h-3.5 w-3.5" />}
                  Capturer sur Wayback Machine
                </button>
                {archiveLinks?.archive_today && (
                  <a
                    href={getCleanArticleUrl(archiveLinks.archive_today)}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800"
                  >
                    Archive.today <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
              {wb && (
                <div className="rounded border border-slate-800 bg-slate-900 p-2 text-[11px] space-y-1">
                  {wb.snapshot_url ? (
                    <a
                      href={getCleanArticleUrl(wb.snapshot_url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-emerald-300 font-bold hover:underline inline-flex items-center gap-1"
                    >
                      ✓ Instantané figé disponible <ExternalLink className="h-3 w-3" />
                    </a>
                  ) : (
                    <div className="text-amber-200 flex items-center gap-1">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                      <span>{wb.note || "Utilisez le lien direct SavePageNow / Archive.today."}</span>
                    </div>
                  )}
                </div>
              )}
            </>
          ) : (
            <p className="text-[11px] text-slate-400">
              Cette vérification provient d&apos;un <strong>fichier local</strong> (WhatsApp/disque) : aucune URL web à soumettre à Wayback. Utilisez le bouton <strong>Sceller Preuve SHA-256</strong> ci-contre pour figer cryptographiquement le fichier.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

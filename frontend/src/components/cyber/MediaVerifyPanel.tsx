import { useState } from "react";
import {
  AlertTriangle,
  Calendar,
  CheckCircle2,
  Copy,
  ExternalLink,
  Eye,
  Film,
  Image as ImageIcon,
  Loader2,
  Printer,
  ScanSearch,
  Search,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { MediaVerificationDetail } from "../../types/api";
import { formatFullDate, formatRelativeTime, getCleanArticleUrl } from "../../utils/safe";

export function MediaVerifyPanel() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();

  const [urlInput, setUrlInput] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [activeFrameIdx, setActiveFrameIdx] = useState<number>(0);

  const historyQuery = useQuery({
    queryKey: ["verify-history"],
    queryFn: () => api.getVerifyHistory(40),
  });

  const effectiveId = selectedId ?? historyQuery.data?.[0]?.id ?? null;

  const detailQuery = useQuery({
    queryKey: ["verify-detail", effectiveId],
    enabled: effectiveId !== null,
    queryFn: () => api.getVerifyDetail(effectiveId!),
  });

  const analyzeUrlMut = useMutation({
    mutationFn: () => api.verifyMediaUrl(urlInput.trim(), true),
    onSuccess: (res: MediaVerificationDetail) => {
      setUrlInput("");
      setSelectedId(res.id);
      const firstKey = Object.keys(res.reverse_results || {})[0];
      setActiveFrameIdx(firstKey ? Number(firstKey) : 0);
      qc.invalidateQueries({ queryKey: ["verify-history"] });
      qc.setQueryData(["verify-detail", res.id], res);
      pushToast(
        res.earliest_date_found
          ? `Vérification terminée — 1ère trace détectée : ${res.earliest_date_found} (${res.earliest_source})`
          : "Analyse & recherche inversée terminées.",
        res.verdict_level === "recycled_old" ? "warning" : "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const analyzeFileMut = useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("auto_reverse_search", "true");
      return api.verifyMediaFile(fd);
    },
    onSuccess: (res: MediaVerificationDetail) => {
      setSelectedId(res.id);
      const firstKey = Object.keys(res.reverse_results || {})[0];
      setActiveFrameIdx(firstKey ? Number(firstKey) : 0);
      qc.invalidateQueries({ queryKey: ["verify-history"] });
      qc.setQueryData(["verify-detail", res.id], res);
      pushToast(
        res.earliest_date_found
          ? `Fichier analysé — 1ère trace détectée : ${res.earliest_date_found}`
          : "Analyse du fichier & recherche inversée terminées.",
        res.verdict_level === "recycled_old" ? "warning" : "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const reverseFrameMut = useMutation({
    mutationFn: ({ id, frameIdx }: { id: number; frameIdx: number }) =>
      api.runVerifyReverseSearch(id, frameIdx),
    onSuccess: (res, vars) => {
      setActiveFrameIdx(vars.frameIdx);
      qc.setQueryData(["verify-detail", res.id], res);
      qc.invalidateQueries({ queryKey: ["verify-history"] });
      pushToast(`Recherche inversée terminée sur le plan #${vars.frameIdx + 1}.`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.deleteVerification(id),
    onSuccess: (_r, id) => {
      if (selectedId === id) setSelectedId(null);
      qc.invalidateQueries({ queryKey: ["verify-history"] });
      pushToast("Enquête média supprimée.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const copyImageAssetToClipboard = async (assetUrl: string) => {
    try {
      const resp = await fetch(assetUrl);
      const blob = await resp.blob();
      // Convertir en PNG pour compatibilité universelle Clipboard API
      const bitmap = await createImageBitmap(blob);
      const canvas = document.createElement("canvas");
      canvas.width = bitmap.width;
      canvas.height = bitmap.height;
      const ctx = canvas.getContext("2d");
      ctx?.drawImage(bitmap, 0, 0);
      const pngBlob: Blob | null = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
      if (pngBlob && "ClipboardItem" in window) {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": pngBlob })]);
        pushToast("Image copiée ! Faites Ctrl+V dans TinEye, Yandex ou Google Lens.", "success");
        return;
      }
      pushToast("Utilisez le lien direct Google Lens / Yandex ou téléchargez l'image.", "info");
    } catch {
      pushToast("Copie image bloquée par le navigateur — utilisez le bouton Google Lens pré-chargé.", "warning");
    }
  };

  const detail = detailQuery.data;
  const isBusy = analyzeUrlMut.isPending || analyzeFileMut.isPending;
  const availableRevKeys = detail ? Object.keys(detail.reverse_results || {}) : [];
  const activeRevKey = availableRevKeys.includes(String(activeFrameIdx))
    ? String(activeFrameIdx)
    : availableRevKeys[0] || "0";
  const activeRev = detail?.reverse_results?.[activeRevKey];

  const verdictStyle = (level: string) => {
    if (level === "recycled_old") return "border-rose-500/60 bg-rose-950/45 text-rose-100";
    if (level === "edited_or_ai") return "border-amber-500/60 bg-amber-950/40 text-amber-100";
    return "border-emerald-500/50 bg-emerald-950/35 text-emerald-100";
  };

  return (
    <div className="space-y-5">
      {/* Zone d'entrée autonome (Lien ou Fichier — 0 clé API, 0 lien avec les dépêches) */}
      <div className="rounded-xl border border-cyan-500/35 bg-slate-900/85 p-4 space-y-3.5">
        <div>
          <h2 className="text-sm font-extrabold text-white flex items-center gap-2">
            <ScanSearch className="h-4 w-4 text-cyan-400" aria-hidden="true" />
            Vérification d&apos;Antériorité — Image &amp; Vidéo Inversée (0 Clé API, Autonome)
          </h2>
          <p className="text-[11px] text-slate-400 mt-0.5">
            Trouvez si une <strong>photo ou vidéo Facebook, TikTok, WhatsApp, YouTube, X ou Telegram</strong> s&apos;est réellement passée aujourd&apos;hui ou a été recyclée il y a plusieurs années : extraction automatique des <strong>plans clés (Keyframes)</strong>, recherche inversée <strong>TinEye (« Plus ancien ») + Yandex + Google Lens pré-chargé + Baidu</strong>, <strong>EXIF/FFmpeg</strong>, <strong>carte ELA photomontage</strong> &amp; <strong>C2PA/IA</strong>.
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
          {/* Entrée par URL */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (urlInput.trim() && !isBusy) analyzeUrlMut.mutate();
            }}
            className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-950/80 p-3 flex flex-col justify-between gap-2.5"
          >
            <label htmlFor="verify-url-input" className="text-[11px] font-bold text-cyan-300">
              Option 1 — Coller un lien (Vidéo Facebook, TikTok, YouTube, X, Instagram, Telegram OU lien d&apos;image)
            </label>
            <div className="flex flex-wrap gap-2">
              <input
                id="verify-url-input"
                type="url"
                required
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="https://www.facebook.com/... ou https://www.tiktok.com/... ou https://.../photo.jpg"
                className="flex-1 min-w-[220px] rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white placeholder:text-slate-500"
              />
              <button
                type="submit"
                disabled={isBusy || !urlInput.trim()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-bold text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                {analyzeUrlMut.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Search className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                <span>{analyzeUrlMut.isPending ? "Enquête en cours..." : "Vérifier ce lien"}</span>
              </button>
            </div>
          </form>

          {/* Entrée par Fichier local (WhatsApp / Telegram / PC) */}
          <label className="rounded-xl border-2 border-dashed border-slate-700 bg-slate-950/75 p-3 flex flex-col items-center justify-center text-center cursor-pointer hover:border-cyan-500/60 transition-colors">
            {analyzeFileMut.isPending ? (
              <Loader2 className="h-5 w-5 text-cyan-400 animate-spin mb-1" aria-hidden="true" />
            ) : (
              <Upload className="h-5 w-5 text-cyan-400 mb-1" aria-hidden="true" />
            )}
            <span className="text-xs font-bold text-slate-100">
              {analyzeFileMut.isPending ? "Découpage & recherche inversée..." : "Option 2 — Déposer Photo ou Vidéo"}
            </span>
            <span className="text-[10px] text-slate-400 mt-0.5">
              JPG, PNG, WebP, MP4, MOV, WebM (WhatsApp / Telegram · max 150 Mo)
            </span>
            <input
              type="file"
              accept="image/*,video/*,.mp4,.mov,.webm,.mkv"
              disabled={isBusy}
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) analyzeFileMut.mutate(f);
                e.target.value = "";
              }}
            />
          </label>
        </div>

        {isBusy && (
          <div className="rounded-lg border border-cyan-500/40 bg-cyan-950/30 px-3 py-2 text-xs text-cyan-200 flex items-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin shrink-0" aria-hidden="true" />
            <span>
              Extraction des plans clés FFmpeg + analyse EXIF/ELA/C2PA + interrogation simultanée TinEye (« Plus ancien »), Yandex Images, Google Lens &amp; Baidu (10–25 s)…
            </span>
          </div>
        )}
      </div>

      {/* Corps principal : Historique à gauche + Résultats d'enquête à droite */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-5">
        {/* Historique */}
        <aside className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 space-y-2.5 h-fit">
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-slate-300">
            Enquêtes Média ({historyQuery.data?.length ?? 0})
          </h3>
          {(historyQuery.data || []).length === 0 ? (
            <p className="text-[11px] text-slate-500">Aucune vérification lancée pour l&apos;instant.</p>
          ) : (
            <div className="space-y-1.5 max-h-[540px] overflow-y-auto pr-1">
              {(historyQuery.data || []).map((h) => {
                const active = effectiveId === h.id;
                return (
                  <div
                    key={h.id}
                    className={`rounded-lg border p-2 transition-colors flex items-start justify-between gap-1.5 ${
                      active ? "border-cyan-500 bg-cyan-950/30" : "border-slate-800 bg-slate-950/75 hover:border-slate-700"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedId(h.id);
                        setActiveFrameIdx(0);
                      }}
                      className="flex-1 text-left min-w-0"
                    >
                      <div className="flex items-center gap-1.5 text-[10px]">
                        {h.media_type === "video" ? (
                          <Film className="h-3 w-3 text-cyan-400 shrink-0" aria-hidden="true" />
                        ) : (
                          <ImageIcon className="h-3 w-3 text-amber-400 shrink-0" aria-hidden="true" />
                        )}
                        <span className="font-mono font-bold text-slate-200">{h.verify_code}</span>
                      </div>
                      <div className="text-[11px] font-semibold text-white truncate mt-0.5">{h.title}</div>
                      <div className="text-[10px] mt-0.5">
                        {h.earliest_date_found ? (
                          <span className={h.verdict_level === "recycled_old" ? "text-rose-300 font-bold" : "text-emerald-300"}>
                            1ère date : {h.earliest_date_found}
                          </span>
                        ) : (
                          <span className="text-slate-500">{formatRelativeTime(h.created_at)}</span>
                        )}
                      </div>
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteMut.mutate(h.id)}
                      aria-label={`Supprimer ${h.verify_code}`}
                      className="p-1 text-slate-500 hover:text-rose-400 shrink-0"
                    >
                      <Trash2 className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </aside>

        {/* Panneau d'investigation détaillé */}
        <section className="lg:col-span-3 space-y-4">
          {!detail ? (
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-10 text-center text-xs text-slate-400">
              Collez un lien vidéo/image ou déposez un fichier ci-dessus pour lancer une vérification complète d&apos;antériorité et de forensique.
            </div>
          ) : (
            <>
              {/* Bandeau Verdict Chronologique */}
              <div className={`rounded-xl border p-4 space-y-2.5 ${verdictStyle(detail.verdict_level)}`}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="rounded bg-slate-950/70 px-2 py-0.5 font-mono font-bold">{detail.verify_code}</span>
                      <span className="uppercase font-extrabold">
                        {detail.media_type === "video" ? "Vidéo" : "Image"} · {detail.platform}
                      </span>
                      {detail.earliest_date_found && (
                        <span className="inline-flex items-center gap-1 rounded bg-slate-950/80 px-2 py-0.5 font-bold">
                          <Calendar className="h-3 w-3" aria-hidden="true" />
                          1ère trace : {detail.earliest_date_found} ({detail.earliest_source})
                        </span>
                      )}
                    </div>
                    <p className="text-sm font-extrabold leading-snug flex items-start gap-2">
                      {detail.verdict_level === "recycled_old" || detail.verdict_level === "edited_or_ai" ? (
                        <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                      ) : (
                        <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                      )}
                      <span>{detail.verdict_text}</span>
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <a
                      href={`/api/verify/${detail.id}/report`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg bg-slate-950/80 border border-white/20 px-3 py-1.5 text-xs font-bold text-white hover:bg-slate-900"
                    >
                      <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                      Fiche A4 / PDF
                    </a>
                    <button
                      type="button"
                      onClick={() => {
                        void navigator.clipboard?.writeText(detail.sha256);
                        pushToast("SHA-256 copié.", "info");
                      }}
                      className="inline-flex items-center gap-1 rounded-lg bg-slate-950/60 border border-white/15 px-2.5 py-1.5 text-[11px] font-mono text-white hover:bg-slate-900"
                    >
                      <Copy className="h-3 w-3" aria-hidden="true" />
                      SHA-256
                    </button>
                  </div>
                </div>
                <div className="text-[11px] opacity-90 flex flex-wrap gap-3">
                  <span>Objet : <strong>{detail.title}</strong></span>
                  {detail.uploader && <span>Auteur : <strong>{detail.uploader}</strong></span>}
                  <span>Analysé : {formatFullDate(detail.created_at)}</span>
                </div>
              </div>

              {/* Planche Contact Keyframes (VIDÉO) OU Comparateur Photo + ELA (IMAGE) */}
              {detail.media_type === "video" ? (
                <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300">
                      Planche Contact — {detail.keyframes.length} Plans Clés (Keyframes FFmpeg)
                    </h3>
                    <span className="text-[11px] text-slate-400">
                      Cliquez sur <strong>Rechercher ce plan</strong> pour vérifier un autre moment de la vidéo.
                    </span>
                  </div>

                  <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-3">
                    {detail.keyframes.map((kf) => {
                      const assetUrl = `/api/verify/${detail.id}/asset/${kf.filename}`;
                      const hasSearched = Boolean(detail.reverse_results?.[String(kf.index)]);
                      const isActive = activeRevKey === String(kf.index);
                      return (
                        <div
                          key={kf.index}
                          className={`rounded-xl border overflow-hidden flex flex-col ${
                            isActive ? "border-cyan-400 ring-1 ring-cyan-400/50 bg-slate-950" : "border-slate-800 bg-slate-950/80"
                          }`}
                        >
                          <div className="relative">
                            <img src={assetUrl} alt={`Plan ${kf.index + 1}`} className="w-full h-24 object-cover bg-black" />
                            <span className="absolute top-1 left-1 rounded bg-black/75 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                              #{kf.index + 1} {kf.approx_sec !== null ? `~${kf.approx_sec}s` : ""}
                            </span>
                            {hasSearched && (
                              <span className="absolute top-1 right-1 rounded bg-emerald-600/90 px-1.5 py-0.5 text-[9px] font-bold text-white">
                                Analysé
                              </span>
                            )}
                          </div>
                          {kf.local_match && (
                            <div className="bg-rose-950/60 px-2 py-1 text-[9.5px] font-bold text-rose-200">
                              ⚠ Déjà en base ({kf.local_match.published_at.slice(0, 10)}
                              {kf.local_match.mirrored ? " · MIROIR !" : ""})
                            </div>
                          )}
                          <div className="p-1.5 flex items-center gap-1 mt-auto">
                            <button
                              type="button"
                              disabled={reverseFrameMut.isPending}
                              onClick={() => {
                                if (hasSearched) {
                                  setActiveFrameIdx(kf.index);
                                } else {
                                  reverseFrameMut.mutate({ id: detail.id, frameIdx: kf.index });
                                }
                              }}
                              className="flex-1 rounded bg-cyan-600/85 py-1 text-[10px] font-bold text-white hover:bg-cyan-500 disabled:opacity-50"
                            >
                              {hasSearched ? "Voir résultats" : "Rechercher ce plan"}
                            </button>
                            <button
                              type="button"
                              onClick={() => void copyImageAssetToClipboard(assetUrl)}
                              title="Copier le plan (Ctrl+V)"
                              className="rounded border border-slate-700 p-1 text-slate-300 hover:bg-slate-800"
                            >
                              <Copy className="h-3 w-3" aria-hidden="true" />
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3 space-y-2">
                    <div className="flex items-center justify-between text-xs font-bold text-slate-200">
                      <span>Image analysée</span>
                      <button
                        type="button"
                        onClick={() => void copyImageAssetToClipboard(`/api/verify/${detail.id}/asset/${detail.main_asset}`)}
                        className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10px] text-cyan-200 hover:bg-slate-800"
                      >
                        <Copy className="h-3 w-3" aria-hidden="true" />
                        Copier (Ctrl+V)
                      </button>
                    </div>
                    <img
                      src={`/api/verify/${detail.id}/asset/${detail.main_asset}`}
                      alt="Image vérifiée"
                      className="w-full max-h-64 object-contain rounded-lg bg-black border border-slate-800"
                    />
                  </div>
                  {detail.ela_asset && (
                    <div className="rounded-xl border border-amber-500/35 bg-slate-900/75 p-3 space-y-2">
                      <div className="flex items-center justify-between text-xs font-bold text-amber-300">
                        <span className="flex items-center gap-1">
                          <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                          Carte Thermique ELA (Détecteur Photomontage)
                        </span>
                      </div>
                      <img
                        src={`/api/verify/${detail.id}/asset/${detail.ela_asset}`}
                        alt="Carte ELA"
                        className="w-full max-h-64 object-contain rounded-lg bg-black border border-slate-800"
                      />
                      <p className="text-[10px] text-slate-400">
                        Les zones anormalement brillantes par rapport au reste de l&apos;image signalent une zone ajoutée, modifiée ou recompressée.
                      </p>
                    </div>
                  )}
                </div>
              )}

              {/* Résultats Recherche Inversée Multi-Moteurs (TinEye + Yandex + Google Lens + Baidu) */}
              {activeRev && (
                <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300 flex items-center gap-1.5">
                        <Sparkles className="h-4 w-4" aria-hidden="true" />
                        Résultats Recherche Inversée — {detail.media_type === "video" ? `Plan clé #${Number(activeRevKey) + 1}` : "Image principale"}
                      </h3>
                      <p className="text-[11px] text-slate-400">
                        TinEye ({activeRev.tineye.count}) · Yandex ({activeRev.yandex.total_raw ?? activeRev.yandex.count}) · Baidu ({activeRev.baidu.count}) · Lien Google Lens pré-chargé prêt en 1 clic.
                      </p>
                    </div>

                    {/* Boutons directs 1-clic vers les 4 grands moteurs (Google Lens déjà pré-chargé !) */}
                    <div className="flex flex-wrap items-center gap-1.5">
                      <a
                        href={getCleanArticleUrl(activeRev.manual_links.google_lens)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-sky-500"
                      >
                        Google Lens (Pré-chargé) <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                      <a
                        href={getCleanArticleUrl(activeRev.manual_links.yandex)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-amber-500"
                      >
                        Yandex Images <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                      <a
                        href={getCleanArticleUrl(activeRev.manual_links.tineye)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-[11px] font-semibold text-slate-200 hover:bg-slate-800"
                      >
                        TinEye (Plus ancien) <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                    </div>
                  </div>

                  {activeRev.blocked_by_sovereign_mode ? (
                    <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200">
                      Recherche Web externe suspendue car le <strong>Mode Souverain Strict</strong> est actif (seule l&apos;analyse locale EXIF/ELA/C2PA/dHash a été exécutée).
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                      {/* TinEye — Premières dates exactes */}
                      <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3 space-y-2">
                        <div className="text-xs font-bold text-rose-300">
                          TinEye — Premières apparitions datées ({activeRev.tineye.count})
                        </div>
                        {activeRev.tineye.items.length === 0 ? (
                          <p className="text-[11px] text-slate-500">
                            Aucune correspondance exacte TinEye ({activeRev.tineye.status}). Essayez un autre plan clé ou ouvrez Google Lens / Yandex ci-dessus.
                          </p>
                        ) : (
                          <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
                            {activeRev.tineye.items.map((it, idx) => (
                              <a
                                key={idx}
                                href={getCleanArticleUrl(it.url)}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="block rounded-lg border border-slate-800 bg-slate-900/70 p-2 hover:border-cyan-500/50 text-[11px]"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="rounded bg-rose-500/20 px-1.5 py-0.5 font-mono font-bold text-rose-200">
                                    {it.crawl_date || "Date N/A"}
                                  </span>
                                  <span className="font-semibold text-cyan-300 truncate">{it.domain}</span>
                                </div>
                                <div className="text-[10px] text-slate-400 truncate mt-1">{it.url}</div>
                              </a>
                            ))}
                          </div>
                        )}
                      </div>

                      {/* Yandex Images — Correspondances visuelles (lieux, visages, recadrages) */}
                      <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3 space-y-2">
                        <div className="text-xs font-bold text-amber-300">
                          Yandex Images — Correspondances visuelles ({activeRev.yandex.count} affichées / {activeRev.yandex.total_raw ?? activeRev.yandex.count})
                        </div>
                        {activeRev.yandex.items.length === 0 ? (
                          <p className="text-[11px] text-slate-500">
                            Aucun résultat Yandex direct ({activeRev.yandex.status}).
                          </p>
                        ) : (
                          <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
                            {activeRev.yandex.items.map((it, idx) => (
                              <a
                                key={idx}
                                href={getCleanArticleUrl(it.url)}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="block rounded-lg border border-slate-800 bg-slate-900/70 p-2 hover:border-amber-500/50 text-[11px]"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="font-semibold text-white truncate">{it.title || it.domain}</span>
                                  {it.inferred_date && (
                                    <span className="rounded bg-amber-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-200 shrink-0">
                                      {it.inferred_date}
                                    </span>
                                  )}
                                </div>
                                <div className="text-[10px] text-slate-400 truncate mt-0.5">
                                  {it.domain} {it.size ? `· ${it.size}` : ""}
                                </div>
                              </a>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Encart Forensique Technique Locale (EXIF / FFmpeg / C2PA / IA) */}
              <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 grid grid-cols-1 md:grid-cols-2 gap-4 text-[11px]">
                <div className="space-y-1.5">
                  <div className="text-xs font-extrabold uppercase text-slate-300">
                    Métadonnées Fichier ({detail.media_type === "video" ? "Conteneur FFmpeg" : "EXIF / GPS"})
                  </div>
                  {detail.media_type === "video" && detail.forensics.video_container ? (
                    <div className="space-y-1 text-slate-300">
                      <div>Date encodage (`creation_time`) : <strong>{detail.forensics.video_container.creation_time || "Absente (nettoyée par la plateforme)"}</strong></div>
                      <div>Encodeur / Logiciel : <strong>{detail.forensics.video_container.encoder || "Non renseigné"}</strong></div>
                      <div>Résolution / Durée : {detail.forensics.video_container.resolution || "—"} · {detail.forensics.video_container.duration_sec ?? "—"} s</div>
                      {detail.forensics.video_container.gps_iso6709 && (
                        <div className="text-emerald-300 font-bold">GPS QuickTime : {detail.forensics.video_container.gps_iso6709}</div>
                      )}
                    </div>
                  ) : detail.forensics.exif ? (
                    <div className="space-y-1 text-slate-300">
                      <div>Dimensions : {detail.forensics.exif.width}×{detail.forensics.exif.height} ({detail.forensics.exif.format})</div>
                      <div>Appareil : {[detail.forensics.exif.camera_make, detail.forensics.exif.camera_model].filter(Boolean).join(" ") || "Absent (nettoyé)"}</div>
                      <div>Date EXIF : <strong>{detail.forensics.exif.datetime_original || "Absente"}</strong></div>
                      {detail.forensics.exif.software && <div>Logiciel : <strong className="text-amber-300">{detail.forensics.exif.software}</strong></div>}
                      {detail.forensics.exif.gps_lat !== null && detail.forensics.exif.gps_lon !== null && (
                        <div className="text-emerald-300 font-bold">GPS EXIF : {detail.forensics.exif.gps_lat}, {detail.forensics.exif.gps_lon}</div>
                      )}
                    </div>
                  ) : null}
                </div>

                <div className="space-y-1.5">
                  <div className="text-xs font-extrabold uppercase text-slate-300">
                    Scan C2PA, Signatures IA &amp; Recyclage Interne (dHash + Miroir)
                  </div>
                  {(() => {
                    const c2pa = detail.forensics.c2pa || detail.forensics.video_container?.c2pa;
                    const markers = c2pa?.markers || [];
                    return markers.length > 0 ? (
                      <div className="flex flex-wrap gap-1.5">
                        {markers.map((m, i) => (
                          <span key={i} className="rounded border border-amber-500/40 bg-amber-950/35 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                            ⚠ {m}
                          </span>
                        ))}
                      </div>
                    ) : (
                      <div className="text-slate-400">Aucun marqueur IA / C2PA détecté dans les en-têtes du fichier.</div>
                    );
                  })()}
                  {detail.forensics.local_dhash?.local_match && (
                    <div className="rounded-lg border border-rose-500/40 bg-rose-950/35 p-2 text-rose-200 font-semibold">
                      ⚠ Correspondance interne dHash (distance {detail.forensics.local_dhash.local_match.distance}/64
                      {detail.forensics.local_dhash.local_match.mirrored ? " — IMAGE RETOURNÉE EN MIROIR !" : ""}) : déjà vue le{" "}
                      {detail.forensics.local_dhash.local_match.published_at.slice(0, 10)} sur {detail.forensics.local_dhash.local_match.source}.
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}

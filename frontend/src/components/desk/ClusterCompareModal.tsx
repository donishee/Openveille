import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  GitCompareArrows,
  Loader2,
  RefreshCw,
  Scale,
  ShieldAlert,
} from "lucide-react";
import { ApiError, api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { ClusterComparisonResponse } from "../../types/api";
import { formatRelativeTime } from "../../utils/safe";
import { CitedText } from "../ui/CitedText";
import { ModalDialog } from "../ui/ModalDialog";

export interface ClusterCompareModalProps {
  open: boolean;
  onClose: () => void;
  clusterKey?: string | null;
  articleId?: number | null;
  titleHint?: string;
  onSelectArticle?: (articleId: number) => void;
}

interface CompareErrorState {
  status: number;
  message: string;
}

export function ClusterCompareModal({
  open,
  onClose,
  clusterKey,
  articleId,
  titleHint,
  onSelectArticle,
}: ClusterCompareModalProps) {
  const [data, setData] = useState<ClusterComparisonResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<CompareErrorState | null>(null);
  const requestSeqRef = useRef(0);
  const pushToast = useDeskStore((s) => s.pushToast);

  const hasTarget = Boolean((clusterKey && clusterKey.trim()) || (articleId != null && articleId > 0));

  const runComparison = useCallback(
    async (forceRefresh = false) => {
      if (!hasTarget) return;
      const reqId = ++requestSeqRef.current;
      setLoading(true);
      setError(null);
      if (forceRefresh) {
        // Garde les données précédentes visibles pendant l'actualisation si déjà présentes
      } else {
        setData(null);
      }

      try {
        const res = await api.compareClusterSources({
          clusterKey: clusterKey?.trim() || undefined,
          articleId: articleId ?? undefined,
          forceRefresh,
        });
        if (requestSeqRef.current !== reqId) return;
        setData(res);
        if (forceRefresh) {
          pushToast("Synthèse comparative actualisée.", "success");
        }
      } catch (err) {
        if (requestSeqRef.current !== reqId) return;
        if (err instanceof ApiError) {
          setError({ status: err.status, message: err.message });
        } else {
          setError({
            status: 502,
            message: err instanceof Error ? err.message : "Erreur inconnue lors de la comparaison.",
          });
        }
      } finally {
        if (requestSeqRef.current === reqId) {
          setLoading(false);
        }
      }
    },
    [articleId, clusterKey, hasTarget, pushToast]
  );

  useEffect(() => {
    if (!open) {
      requestSeqRef.current += 1;
      setLoading(false);
      return;
    }
    if (!hasTarget) {
      setData(null);
      setError({
        status: 400,
        message: "Aucun identifiant de cluster ou de dépêche fourni pour comparer les sources.",
      });
      return;
    }
    void runComparison(false);
  }, [open, hasTarget, runComparison]);

  const handleSelectArticle = useCallback(
    (targetArticleId: number) => {
      if (onSelectArticle) {
        onSelectArticle(targetArticleId);
        return;
      }
      const store = useDeskStore.getState();
      store.setActiveSection("desk");
      store.selectArticle(targetArticleId);
      onClose();
    },
    [onClose, onSelectArticle]
  );

  const sourceMetaByArticleId = useMemo(() => {
    const map = new Map<number, ClusterComparisonResponse["sources_meta"][number]>();
    for (const m of data?.sources_meta || []) {
      const id = m.article_id ?? m.id;
      if (typeof id === "number" && id > 0) {
        map.set(id, m);
      }
    }
    return map;
  }, [data?.sources_meta]);

  const subtitle = titleHint
    ? titleHint
    : data?.cluster_key
      ? `Cluster ${data.cluster_key}`
      : clusterKey
        ? `Cluster ${clusterKey}`
        : articleId
          ? `Dépêche #${articleId}`
          : undefined;

  const isPartialCoverage =
    data != null && (data.coverage_status === "partial" || data.sources_count < 5);

  return (
    <ModalDialog
      open={open}
      onClose={onClose}
      title="Synthèse Comparée Multi-Sources"
      subtitle={subtitle}
      maxWidthClass="w-full max-w-5xl"
      footer={
        <div className="flex w-full items-center justify-between gap-2">
          <span className="text-[11px] text-slate-400 ov-mono">
            {data?.cache_key ? `Clé : ${data.cache_key}` : "Analyse comparative à la demande"}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={loading || !hasTarget}
              onClick={() => void runComparison(true)}
              className="inline-flex items-center gap-1.5 rounded border border-[#2f343c] bg-[#252a31] px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-[#4c90f0] hover:text-white disabled:opacity-50 transition-colors"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
              Réactualiser
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded border border-[#2f343c] bg-[#111418] px-3 py-1.5 text-xs font-semibold text-slate-300 hover:bg-[#252a31] hover:text-white transition-colors"
            >
              Fermer
            </button>
          </div>
        </div>
      }
    >
      <div className="space-y-4">
        {/* État de chargement initial */}
        {loading && !data && (
          <div className="space-y-3 py-2" aria-busy="true" aria-label="Comparaison des sources en cours">
            <div className="flex items-center gap-2 rounded border border-[#4c90f0]/30 bg-[#162436]/50 px-3 py-2.5 text-xs text-[#8abbff]">
              <Loader2 className="h-4 w-4 animate-spin shrink-0 text-[#4c90f0]" aria-hidden="true" />
              <span>Recoupement multi-sources et analyse comparative des angles par le moteur IA…</span>
            </div>
            <div className="h-16 animate-pulse rounded border border-[#2f343c] bg-[#111418]" />
            <div className="h-28 animate-pulse rounded border border-[#2f343c] bg-[#111418]" />
            <div className="h-36 animate-pulse rounded border border-[#2f343c] bg-[#111418]" />
          </div>
        )}

        {/* Gestion des erreurs HTTP (503 / 400 / 502 / 404) */}
        {error && (
          <div
            role="alert"
            className={`rounded border p-4 space-y-2.5 ${
              error.status === 503
                ? "border-amber-600/50 bg-amber-950/40 text-amber-100"
                : error.status === 400
                  ? "border-amber-600/40 bg-amber-950/30 text-amber-200"
                  : "border-rose-600/50 bg-rose-950/40 text-rose-100"
            }`}
          >
            <div className="flex items-start gap-2.5">
              {error.status === 503 ? (
                <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400 mt-0.5" aria-hidden="true" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400 mt-0.5" aria-hidden="true" />
              )}
              <div className="space-y-1 flex-1 min-w-0">
                <h2 className="text-xs font-bold uppercase tracking-wider">
                  {error.status === 503
                    ? "Moteur IA désactivé ou indisponible (503)"
                    : error.status === 400
                      ? "Comparaison impossible (sources insuffisantes)"
                      : `Échec de la synthèse comparée (${error.status})`}
                </h2>
                <p className="text-xs leading-relaxed opacity-90">{error.message}</p>
                {error.status === 503 && (
                  <p className="text-[11px] text-amber-200/80">
                    Activez ou configurez un fournisseur IA (Ollama, Gemini ou OpenAI-compat) dans l&apos;onglet{" "}
                    <span className="font-mono font-semibold">IA</span> pour lancer cette comparaison.
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => void runComparison(false)}
                disabled={loading || !hasTarget}
                className="shrink-0 inline-flex items-center gap-1 rounded border border-slate-600 bg-[#1c2127] px-2.5 py-1 text-[11px] font-semibold text-slate-100 hover:border-[#4c90f0] disabled:opacity-50"
              >
                <RefreshCw className="h-3 w-3" aria-hidden="true" />
                Réessayer
              </button>
            </div>
          </div>
        )}

        {/* Contenu structuré de comparaison */}
        {data && (
          <>
            {/* Barre méta & couverture */}
            <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#2f343c] bg-[#111418] px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded border border-[#4c90f0]/40 bg-[#162436] px-2 py-0.5 text-[11px] font-semibold text-[#8abbff] ov-tabular">
                  <GitCompareArrows className="h-3.5 w-3.5 text-[#4c90f0]" aria-hidden="true" />
                  {data.sources_count} source{data.sources_count > 1 ? "s" : ""} comparée
                  {data.sources_count > 1 ? "s" : ""}
                </span>

                {(isPartialCoverage || data.coverage_note) && (
                  <span
                    className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-semibold ${
                      isPartialCoverage
                        ? "border-amber-600/50 bg-amber-950/60 text-amber-200"
                        : "border-slate-700 bg-[#252a31] text-slate-300"
                    }`}
                  >
                    {isPartialCoverage && <AlertTriangle className="h-3 w-3 text-amber-400" aria-hidden="true" />}
                    {data.coverage_note || "Couverture partielle (< 5 sources)"}
                  </span>
                )}
              </div>

              <div className="flex items-center gap-2 text-[11px] text-slate-400 ov-tabular">
                <span
                  className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                    data.cached
                      ? "border-emerald-700/50 bg-emerald-950/50 text-emerald-300"
                      : "border-[#4c90f0]/40 bg-[#162436]/70 text-[#8abbff]"
                  }`}
                >
                  {data.cached ? "Cache" : "Analyse IA"}
                </span>
                {data.cached_at && <span>{formatRelativeTime(data.cached_at)}</span>}
              </div>
            </div>

            {/* 1. Résumé de l'événement */}
            <section className="rounded border border-[#2f343c] bg-[#111418] p-3.5 space-y-1.5">
              <h2 className="text-[11px] font-bold uppercase tracking-wider text-[#8abbff]">
                Résumé de l&apos;événement
              </h2>
              <p className="text-xs leading-6 text-slate-100">
                <CitedText text={data.evenement_resume} onSelectArticle={handleSelectArticle} />
              </p>
            </section>

            {/* 2. Faits confirmés par tous */}
            <section className="rounded border border-[#2f343c] bg-[#111418] p-3.5 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-[11px] font-bold uppercase tracking-wider text-emerald-300 flex items-center gap-1.5">
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  Faits confirmés par tous ({data.faits_confirmes_par_tous.length})
                </h2>
              </div>

              {data.faits_confirmes_par_tous.length === 0 ? (
                <p className="text-xs text-slate-400">
                  Aucun fait strictement unanime dégagé sur l&apos;ensemble des sources comparées.
                </p>
              ) : (
                <ul className="space-y-2">
                  {data.faits_confirmes_par_tous.map((item, idx) => (
                    <li
                      key={idx}
                      className="rounded border border-[#2f343c] bg-[#1c2127] px-3 py-2.5 space-y-1.5"
                    >
                      <p className="text-xs leading-5 text-slate-100">
                        <CitedText text={item.fait} onSelectArticle={handleSelectArticle} />
                      </p>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {item.sources.map((src) => (
                          <span
                            key={src}
                            className="rounded border border-emerald-700/40 bg-emerald-950/40 px-1.5 py-0.5 text-[10px] font-medium text-emerald-200"
                          >
                            {src}
                          </span>
                        ))}
                        {item.article_ids.map((artId) => (
                          <button
                            key={artId}
                            type="button"
                            onClick={() => handleSelectArticle(artId)}
                            className="rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 font-mono ov-tabular text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors"
                          >
                            #{artId}
                          </button>
                        ))}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {/* 3. Points divergents ou non confirmés */}
            <section className="rounded border border-[#2f343c] bg-[#111418] p-3.5 space-y-2.5">
              <h2 className="text-[11px] font-bold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                Points divergents ou non confirmés ({data.points_divergents_ou_non_confirmes.length})
              </h2>

              {data.points_divergents_ou_non_confirmes.length === 0 ? (
                <p className="text-xs text-slate-400">
                  Aucune divergence majeure ou allégation non confirmée relevée entre les sources.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-[#2f343c] text-[10px] font-bold uppercase tracking-wider text-slate-400">
                        <th className="py-2 pr-3">Point</th>
                        <th className="py-2 px-3 whitespace-nowrap">Statut</th>
                        <th className="py-2 px-3">Versions en présence</th>
                        <th className="py-2 pl-3 text-right whitespace-nowrap">Sources</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#252a31]">
                      {data.points_divergents_ou_non_confirmes.map((pt, idx) => {
                        const isDivergent = pt.statut === "divergent";
                        return (
                          <tr key={idx} className="align-top hover:bg-[#1c2127]/70">
                            <td className="py-2.5 pr-3 font-semibold text-slate-100 min-w-[160px]">
                              {pt.point}
                            </td>
                            <td className="py-2.5 px-3 whitespace-nowrap">
                              <span
                                className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ${
                                  isDivergent
                                    ? "border-rose-500/50 bg-rose-950/60 text-rose-200"
                                    : "border-amber-500/50 bg-amber-950/60 text-amber-200"
                                }`}
                              >
                                {isDivergent ? "Divergent" : "Non confirmé"}
                              </span>
                            </td>
                            <td className="py-2.5 px-3 text-slate-200 leading-5">
                              <CitedText text={pt.versions_en_presence} onSelectArticle={handleSelectArticle} />
                            </td>
                            <td className="py-2.5 pl-3 text-right whitespace-nowrap">
                              <div className="inline-flex flex-wrap justify-end gap-1">
                                {pt.article_ids.map((artId) => (
                                  <button
                                    key={artId}
                                    type="button"
                                    onClick={() => handleSelectArticle(artId)}
                                    className="rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 font-mono ov-tabular text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors"
                                  >
                                    #{artId}
                                  </button>
                                ))}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {/* 4. Angle & biais par source */}
            <section className="rounded border border-[#2f343c] bg-[#111418] p-3.5 space-y-2.5">
              <h2 className="text-[11px] font-bold uppercase tracking-wider text-slate-200 flex items-center gap-1.5">
                <Scale className="h-3.5 w-3.5 text-[#4c90f0]" aria-hidden="true" />
                Angle &amp; biais par source ({data.angles_biais_par_source.length})
              </h2>

              {data.angles_biais_par_source.length === 0 ? (
                <p className="text-xs text-slate-400">Aucune analyse d&apos;angle par source disponible.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-[#2f343c] text-[10px] font-bold uppercase tracking-wider text-slate-400">
                        <th className="py-2 pr-3">Source</th>
                        <th className="py-2 px-3">Angle éditorial</th>
                        <th className="py-2 px-3">Biais détecté</th>
                        <th className="py-2 px-3">Ton / Cadre</th>
                        <th className="py-2 pl-3 text-right">Dépêche</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#252a31]">
                      {data.angles_biais_par_source.map((src, idx) => {
                        const meta =
                          typeof src.article_id === "number"
                            ? sourceMetaByArticleId.get(src.article_id)
                            : undefined;
                        const grade = meta?.reliability_grade || meta?.reliability_score;
                        return (
                          <tr key={`${src.source_name}-${idx}`} className="align-top hover:bg-[#1c2127]/70">
                            <td className="py-2.5 pr-3 font-semibold text-slate-100 whitespace-nowrap">
                              <div className="flex items-center gap-1.5">
                                <span>{src.source_name}</span>
                                {grade && (
                                  <span className="rounded border border-slate-700 bg-[#252a31] px-1 py-0.5 font-mono ov-tabular text-[10px] text-slate-300">
                                    {grade}
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="py-2.5 px-3 text-slate-200 leading-5">
                              <CitedText text={src.angle_editorial} onSelectArticle={handleSelectArticle} />
                            </td>
                            <td className="py-2.5 px-3 text-slate-300 leading-5">{src.biais_detecte}</td>
                            <td className="py-2.5 px-3 text-slate-300 leading-5">{src.tons_ou_cadre}</td>
                            <td className="py-2.5 pl-3 text-right whitespace-nowrap">
                              {typeof src.article_id === "number" && src.article_id > 0 ? (
                                <button
                                  type="button"
                                  onClick={() => handleSelectArticle(src.article_id!)}
                                  className="rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 font-mono ov-tabular text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors"
                                >
                                  #{src.article_id}
                                </button>
                              ) : (
                                <span className="text-slate-500">—</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )}
      </div>
    </ModalDialog>
  );
}

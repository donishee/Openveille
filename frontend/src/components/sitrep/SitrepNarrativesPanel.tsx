import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  GitBranch,
  Loader2,
  Megaphone,
  MessageSquareQuote,
  Radio,
  RefreshCw,
  Scale,
  ShieldAlert,
  Sparkles,
  Users,
} from "lucide-react";
import { ApiError, api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { AiWindowHours, SitrepNarrativesResponse } from "../../types/api";
import { formatRelativeTime } from "../../utils/safe";
import { CitedText } from "../ui/CitedText";

const WINDOW_OPTIONS: AiWindowHours[] = [6, 12, 24];

interface NarrativesErrorState {
  status: number;
  message: string;
}

function getEtapeMeta(etape: string): { label: string; badgeClass: string } {
  switch (etape) {
    case "source_initiale":
      return {
        label: "Source initiale",
        badgeClass: "border-emerald-700/50 bg-emerald-950/60 text-emerald-300",
      };
    case "relais":
      return {
        label: "Relais",
        badgeClass: "border-[#4c90f0]/50 bg-[#162436] text-[#8abbff]",
      };
    case "derive_angle":
      return {
        label: "Dérive d'angle",
        badgeClass: "border-amber-600/50 bg-amber-950/60 text-amber-300",
      };
    default:
      return {
        label: etape || "Étape",
        badgeClass: "border-[#2f343c] bg-[#252a31] text-slate-300",
      };
  }
}

function getCanalMeta(canalType: string): { label: string; badgeClass: string } {
  switch (canalType) {
    case "officiel":
      return {
        label: "Officiel",
        badgeClass: "border-[#4c90f0]/45 bg-[#1b314d]/70 text-[#c5dcfb]",
      };
    case "presse":
      return {
        label: "Presse",
        badgeClass: "border-emerald-700/45 bg-emerald-950/50 text-emerald-300",
      };
    case "militant_osint":
      return {
        label: "Militant / OSINT",
        badgeClass: "border-rose-600/45 bg-rose-950/50 text-rose-300",
      };
    default:
      return {
        label: canalType || "Canal",
        badgeClass: "border-[#2f343c] bg-[#252a31] text-slate-300",
      };
  }
}

export function SitrepNarrativesPanel() {
  const [hours, setHours] = useState<AiWindowHours>(24);
  const [data, setData] = useState<SitrepNarrativesResponse | null>(null);
  const [cacheLoading, setCacheLoading] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<NarrativesErrorState | null>(null);

  const requestSeqRef = useRef(0);
  const pushToast = useDeskStore((s) => s.pushToast);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);

  const openArticle = useCallback(
    (articleId: number) => {
      setActiveSection("desk");
      selectArticle(articleId);
    },
    [selectArticle, setActiveSection]
  );

  // Lecture passive du cache uniquement (aucun appel IA automatique)
  useEffect(() => {
    const reqId = ++requestSeqRef.current;
    let active = true;
    setCacheLoading(true);
    setError(null);

    api
      .getAiModuleCache<SitrepNarrativesResponse>("r1_narratives", `r1_narratives:${hours}h`)
      .then((res) => {
        if (!active || requestSeqRef.current !== reqId) return;
        if (res.cached && res.data) {
          setData({
            ...res.data,
            cached: true,
            cached_at: res.cached_at ?? res.data.cached_at ?? "",
            cache_key: res.cache_key || res.data.cache_key,
          });
        } else {
          setData(null);
        }
      })
      .catch(() => {
        if (!active || requestSeqRef.current !== reqId) return;
        setData(null);
      })
      .finally(() => {
        if (active && requestSeqRef.current === reqId) {
          setCacheLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [hours]);

  const runAnalysis = useCallback(
    async (forceRefresh: boolean) => {
      const reqId = ++requestSeqRef.current;
      setAnalyzing(true);
      setError(null);

      try {
        const res = await api.analyzeSitrepNarratives(hours, forceRefresh);
        if (requestSeqRef.current !== reqId) return;
        setData(res);
        pushToast(
          forceRefresh
            ? `Narratifs actualisés sur ${hours}h.`
            : res.cached
              ? `Narratifs ${hours}h restaurés depuis le cache.`
              : `Analyse des narratifs ${hours}h terminée.`,
          "success"
        );
      } catch (err) {
        if (requestSeqRef.current !== reqId) return;
        const status = err instanceof ApiError ? err.status : 502;
        const message =
          err instanceof Error
            ? err.message
            : "Erreur inattendue lors de l'analyse des narratifs.";
        setError({ status, message });
        if (status === 503) {
          pushToast(
            "Moteur IA désactivé ou indisponible (503). Vérifiez l'onglet IA.",
            "warning"
          );
        } else if (status === 400) {
          pushToast(message, "warning");
        } else {
          pushToast(message, "error");
        }
      } finally {
        if (requestSeqRef.current === reqId) {
          setAnalyzing(false);
        }
      }
    },
    [hours, pushToast]
  );

  const breakdown = data?.sources_breakdown;
  const narratives = data?.narratives ?? [];

  return (
    <div className="space-y-4">
      {/* Barre de contrôle R1 */}
      <section className="ov-card rounded-md p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-100 flex items-center gap-2">
              <Radio className="h-4 w-4 text-[#4c90f0]" aria-hidden="true" />
              Détecteur de Narratifs &amp; Liens de Propagande
            </h2>
            <p className="text-xs text-slate-400">
              Regroupement en 1 appel IA des dépêches presse/officielles, canaux Telegram et pages Facebook suivies (fenêtre 6h, 12h ou 24h).
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Sélecteur explicite 6h / 12h / 24h */}
            <div
              role="group"
              aria-label="Fenêtre d'analyse des narratifs"
              className="inline-flex rounded border border-[#2f343c] bg-[#111418] p-0.5"
            >
              {WINDOW_OPTIONS.map((opt) => {
                const active = hours === opt;
                return (
                  <button
                    key={opt}
                    type="button"
                    aria-pressed={active}
                    disabled={analyzing}
                    onClick={() => setHours(opt)}
                    className={`rounded-[3px] px-2.5 py-1 text-xs font-semibold ov-tabular transition-colors disabled:opacity-60 ${
                      active
                        ? "bg-[#2d72d2] text-white"
                        : "text-slate-300 hover:bg-[#252a31] hover:text-white"
                    }`}
                  >
                    {opt}h
                  </button>
                );
              })}
            </div>

            <button
              type="button"
              disabled={analyzing}
              onClick={() => void runAnalysis(false)}
              className="inline-flex items-center gap-1.5 rounded border border-[#4c90f0]/60 bg-[#2d72d2] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#215db0] disabled:opacity-50 transition-colors"
            >
              {analyzing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              Analyser les narratifs
            </button>

            <button
              type="button"
              disabled={analyzing}
              onClick={() => void runAnalysis(true)}
              className="inline-flex items-center gap-1.5 rounded border border-[#2f343c] bg-[#252a31] px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-[#4c90f0] hover:text-white disabled:opacity-50 transition-colors"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${analyzing ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              Actualiser
            </button>
          </div>
        </div>

        {/* Métadonnées sources_breakdown & statut cache */}
        {data && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#2f343c] pt-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded border border-[#2f343c] bg-[#111418] px-2 py-0.5 text-[11px] font-medium text-slate-200 ov-tabular">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
                Dépêches / Officiels :{" "}
                <strong className="text-white">{breakdown?.press_official ?? 0}</strong>
              </span>
              <span className="inline-flex items-center gap-1.5 rounded border border-[#2f343c] bg-[#111418] px-2 py-0.5 text-[11px] font-medium text-slate-200 ov-tabular">
                <span className="h-1.5 w-1.5 rounded-full bg-[#4c90f0]" aria-hidden="true" />
                Telegram : <strong className="text-white">{breakdown?.telegram ?? 0}</strong>
              </span>
              <span className="inline-flex items-center gap-1.5 rounded border border-[#2f343c] bg-[#111418] px-2 py-0.5 text-[11px] font-medium text-slate-200 ov-tabular">
                <span className="h-1.5 w-1.5 rounded-full bg-amber-400" aria-hidden="true" />
                Facebook : <strong className="text-white">{breakdown?.facebook ?? 0}</strong>
              </span>
              <span className="rounded border border-[#4c90f0]/35 bg-[#162436] px-2 py-0.5 text-[11px] font-semibold text-[#8abbff] ov-tabular">
                {breakdown?.total_analyzed ?? 0} source(s) analysée(s)
              </span>
            </div>

            <div className="flex items-center gap-2 text-[11px] text-slate-400 ov-tabular">
              <span
                className={`rounded border px-1.5 py-0.5 ov-mono text-[10px] ${
                  data.cached
                    ? "border-emerald-700/50 bg-emerald-950/50 text-emerald-300"
                    : "border-[#4c90f0]/40 bg-[#162436]/70 text-[#8abbff]"
                }`}
              >
                {data.cached ? "Cache" : "Analyse IA"}
              </span>
              {data.cache_key && (
                <span className="ov-mono text-[10px] text-slate-500">{data.cache_key}</span>
              )}
              {data.cached_at && <span>{formatRelativeTime(data.cached_at)}</span>}
            </div>
          </div>
        )}
      </section>

      {/* Bannière d'erreur explicite (503 / 400 / 502) */}
      {error && (
        <div
          role="alert"
          className={`rounded-md border p-4 ${
            error.status === 503
              ? "border-amber-600/50 bg-amber-950/40 text-amber-100"
              : error.status === 400
                ? "border-amber-600/40 bg-amber-950/30 text-amber-200"
                : "border-rose-600/50 bg-rose-950/40 text-rose-100"
          }`}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-2.5 min-w-0">
              {error.status === 503 ? (
                <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400 mt-0.5" aria-hidden="true" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400 mt-0.5" aria-hidden="true" />
              )}
              <div className="space-y-1 min-w-0">
                <h3 className="text-xs font-bold uppercase tracking-wider">
                  {error.status === 503
                    ? "IA désactivée ou indisponible (503)"
                    : error.status === 400
                      ? `Fenêtre ${hours}h vide ou insuffisante (400)`
                      : `Erreur d'analyse des narratifs (${error.status})`}
                </h3>
                <p className="text-xs leading-relaxed opacity-90">{error.message}</p>
                {error.status === 503 && (
                  <p className="text-[11px] text-amber-200/80">
                    Activez un fournisseur IA (Ollama, Gemini ou OpenAI-compat) dans l&apos;onglet{" "}
                    <span className="ov-mono font-semibold">IA</span> pour lancer cette détection.
                  </p>
                )}
              </div>
            </div>
            <button
              type="button"
              disabled={analyzing}
              onClick={() => void runAnalysis(false)}
              className="shrink-0 inline-flex items-center gap-1 rounded border border-[#383e47] bg-[#1c2127] px-2.5 py-1 text-[11px] font-semibold text-slate-100 hover:border-[#4c90f0] disabled:opacity-50"
            >
              <RefreshCw className="h-3 w-3" aria-hidden="true" />
              Réessayer
            </button>
          </div>
        </div>
      )}

      {/* État chargement */}
      {(analyzing || cacheLoading) && !data && (
        <div
          className="space-y-3"
          aria-busy="true"
          aria-label="Chargement de l'analyse des narratifs"
        >
          {analyzing && (
            <div className="flex items-center gap-2 rounded border border-[#4c90f0]/35 bg-[#162436]/50 px-3 py-2.5 text-xs text-[#8abbff]">
              <Loader2 className="h-4 w-4 animate-spin text-[#4c90f0]" aria-hidden="true" />
              <span>
                Analyse des narratifs, éléments de langage et contradictions sur les {hours} dernières heures…
              </span>
            </div>
          )}
          <div className="h-24 animate-pulse rounded-md border border-[#2f343c] bg-[#1c2127]" />
          <div className="h-52 animate-pulse rounded-md border border-[#2f343c] bg-[#1c2127]" />
        </div>
      )}

      {/* État initial sans cache (zéro appel automatique) */}
      {!analyzing && !cacheLoading && !data && !error && (
        <section className="ov-card rounded-md p-6 text-center space-y-3">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded border border-[#2f343c] bg-[#111418]">
            <Megaphone className="h-5 w-5 text-[#4c90f0]" aria-hidden="true" />
          </div>
          <div className="space-y-1 max-w-xl mx-auto">
            <h3 className="text-sm font-bold text-slate-100">
              Aucune analyse en cache pour la fenêtre {hours}h
            </h3>
            <p className="text-xs text-slate-400">
              Cliquez sur <strong className="text-slate-200">Analyser les narratifs</strong> pour croiser en un seul appel IA les dépêches officielles/presse, canaux Telegram et pages Facebook suivies sur {hours}h.
            </p>
          </div>
          <div>
            <button
              type="button"
              onClick={() => void runAnalysis(false)}
              className="inline-flex items-center gap-1.5 rounded border border-[#4c90f0]/60 bg-[#2d72d2] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#215db0] transition-colors"
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              Analyser les narratifs ({hours}h)
            </button>
          </div>
        </section>
      )}

      {/* Résultats structurés R1 */}
      {data && (
        <div className="space-y-4">
          {/* Synthèse de fenêtre */}
          <section className="ov-card rounded-md p-4 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[11px] font-bold uppercase tracking-wider text-[#8abbff]">
                Synthèse du paysage informationnel ({data.hours}h)
              </h3>
              {data.facebook_post_ids && data.facebook_post_ids.length > 0 && (
                <span className="text-[11px] text-slate-400 ov-mono">
                  {data.facebook_post_ids.length} post(s) Facebook natif(s) inclus
                </span>
              )}
            </div>
            <p className="text-xs leading-6 text-slate-100 whitespace-pre-line">
              <CitedText text={data.window_summary} onSelectArticle={openArticle} />
            </p>
          </section>

          {narratives.length === 0 ? (
            <section className="ov-card rounded-md p-5 text-center text-xs text-slate-400">
              Aucun narratif coordonné dominant dégagé sur cette fenêtre.
            </section>
          ) : (
            <div className="space-y-4">
              {narratives.map((nar, idx) => (
                <article
                  key={`${nar.narrative_title}-${idx}`}
                  className="ov-card rounded-md p-4 space-y-4"
                >
                  {/* En-tête narratif & thèse poussée */}
                  <header className="space-y-2 border-b border-[#2f343c] pb-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="inline-flex h-5 min-w-5 items-center justify-center rounded border border-[#4c90f0]/50 bg-[#162436] px-1.5 ov-mono text-[11px] font-bold text-[#8abbff]">
                          N{idx + 1}
                        </span>
                        <h3 className="text-sm font-bold text-white">{nar.narrative_title}</h3>
                      </div>

                      {nar.article_ids && nar.article_ids.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1">
                          {nar.article_ids.map((artId) => (
                            <button
                              key={artId}
                              type="button"
                              onClick={() => openArticle(artId)}
                              className="rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 ov-mono text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors"
                            >
                              #{artId}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="rounded border border-[#2f343c] bg-[#111418] px-3 py-2.5">
                      <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">
                        Thèse poussée
                      </div>
                      <p className="text-xs leading-6 text-slate-100">
                        <CitedText text={nar.these_poussee} onSelectArticle={openArticle} />
                      </p>
                    </div>
                  </header>

                  {/* Éléments de langage & Acteurs amplificateurs */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div className="rounded border border-[#2f343c] bg-[#111418] p-3 space-y-2">
                      <h4 className="text-[11px] font-bold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
                        <MessageSquareQuote className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                        Éléments de langage répétés ({nar.elements_de_langage?.length ?? 0})
                      </h4>
                      {!nar.elements_de_langage || nar.elements_de_langage.length === 0 ? (
                        <p className="text-xs text-slate-400">Aucun slogan ou élément lexical récurrent isolé.</p>
                      ) : (
                        <div className="flex flex-wrap gap-1.5">
                          {nar.elements_de_langage.map((el, i) => (
                            <span
                              key={`${el}-${i}`}
                              className="rounded-[3px] border border-amber-600/40 bg-amber-950/40 px-2 py-0.5 text-[11px] font-medium text-amber-200"
                            >
                              « {el} »
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="rounded border border-[#2f343c] bg-[#111418] p-3 space-y-2">
                      <h4 className="text-[11px] font-bold uppercase tracking-wider text-[#8abbff] flex items-center gap-1.5">
                        <Users className="h-3.5 w-3.5 text-[#4c90f0]" aria-hidden="true" />
                        Acteurs amplificateurs ({nar.acteurs_amplificateurs?.length ?? 0})
                      </h4>
                      {!nar.acteurs_amplificateurs || nar.acteurs_amplificateurs.length === 0 ? (
                        <p className="text-xs text-slate-400">Aucun acteur amplificateur spécifique relevé.</p>
                      ) : (
                        <div className="flex flex-wrap gap-1.5">
                          {nar.acteurs_amplificateurs.map((act, i) => (
                            <span
                              key={`${act}-${i}`}
                              className="rounded-[3px] border border-[#4c90f0]/40 bg-[#162436] px-2 py-0.5 text-[11px] font-semibold text-[#c5dcfb]"
                            >
                              {act}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Chronologie de reprise */}
                  <div className="rounded border border-[#2f343c] bg-[#111418] p-3 space-y-2.5">
                    <h4 className="text-[11px] font-bold uppercase tracking-wider text-emerald-300 flex items-center gap-1.5">
                      <GitBranch className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                      Chronologie de reprise (Source initiale <ArrowRight className="inline h-3 w-3" aria-hidden="true" /> Relais <ArrowRight className="inline h-3 w-3" aria-hidden="true" /> Dérive d&apos;angle)
                    </h4>

                    {!nar.chronologie_reprise || nar.chronologie_reprise.length === 0 ? (
                      <p className="text-xs text-slate-400">Aucune séquence chronologique détaillée disponible.</p>
                    ) : (
                      <ol className="space-y-2">
                        {nar.chronologie_reprise.map((step, sIdx) => {
                          const etapeMeta = getEtapeMeta(step.etape);
                          const canalMeta = getCanalMeta(step.canal_type);
                          return (
                            <li
                              key={`${step.source}-${sIdx}`}
                              className="rounded border border-[#2f343c] bg-[#1c2127] px-3 py-2.5 space-y-1.5"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span
                                    className={`rounded-[3px] border px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ${etapeMeta.badgeClass}`}
                                  >
                                    {etapeMeta.label}
                                  </span>
                                  <span
                                    className={`rounded-[3px] border px-1.5 py-0.5 text-[10px] font-semibold ${canalMeta.badgeClass}`}
                                  >
                                    {canalMeta.label}
                                  </span>
                                  <span className="text-xs font-bold text-slate-100">{step.source}</span>
                                </div>

                                <div className="flex items-center gap-2">
                                  {step.horodatage && (
                                    <span className="ov-mono text-[11px] text-slate-400">
                                      {step.horodatage}
                                    </span>
                                  )}
                                  {typeof step.article_id === "number" && step.article_id > 0 && (
                                    <button
                                      type="button"
                                      onClick={() => openArticle(step.article_id!)}
                                      className="rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 ov-mono text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors"
                                    >
                                      #{step.article_id}
                                    </button>
                                  )}
                                </div>
                              </div>

                              <p className="text-xs leading-5 text-slate-200">
                                <CitedText text={step.angle_observe} onSelectArticle={openArticle} />
                              </p>
                            </li>
                          );
                        })}
                      </ol>
                    )}
                  </div>

                  {/* Contradictions factuelles Médias officiels vs Canaux militants */}
                  <div className="rounded border border-[#2f343c] bg-[#111418] p-3 space-y-2.5">
                    <h4 className="text-[11px] font-bold uppercase tracking-wider text-rose-300 flex items-center gap-1.5">
                      <Scale className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
                      Contradictions factuelles : Médias officiels vs Canaux militants ({nar.contradictions_factuelles?.length ?? 0})
                    </h4>

                    {!nar.contradictions_factuelles || nar.contradictions_factuelles.length === 0 ? (
                      <p className="text-xs text-slate-400">
                        Aucune contradiction factuelle majeure relevée pour ce narratif.
                      </p>
                    ) : (
                      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Tableau des contradictions factuelles">
                        <table className="w-full text-left border-collapse text-xs">
                          <thead>
                            <tr className="border-b border-[#2f343c] text-[10px] font-bold uppercase tracking-wider text-slate-400">
                              <th scope="col" className="py-2 pr-3">Sujet</th>
                              <th scope="col" className="py-2 px-3">Médias officiels</th>
                              <th scope="col" className="py-2 px-3">Canaux militants</th>
                              <th scope="col" className="py-2 pl-3 text-right whitespace-nowrap">Sources</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-[#252a31]">
                            {nar.contradictions_factuelles.map((c, cIdx) => (
                              <tr key={`${c.sujet}-${cIdx}`} className="align-top hover:bg-[#1c2127]/70">
                                <td className="py-2.5 pr-3 font-semibold text-slate-100 min-w-[150px]">
                                  {c.sujet}
                                </td>
                                <td className="py-2.5 px-3 text-slate-200 leading-5">
                                  <CitedText text={c.version_medias_officiels} onSelectArticle={openArticle} />
                                </td>
                                <td className="py-2.5 px-3 text-rose-200/90 leading-5">
                                  <CitedText text={c.version_canaux_militants} onSelectArticle={openArticle} />
                                </td>
                                <td className="py-2.5 pl-3 text-right whitespace-nowrap">
                                  <div className="inline-flex flex-wrap justify-end gap-1">
                                    {(c.article_ids ?? []).map((artId) => (
                                      <button
                                        key={artId}
                                        type="button"
                                        onClick={() => openArticle(artId)}
                                        className="rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 ov-mono text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors"
                                      >
                                        #{artId}
                                      </button>
                                    ))}
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

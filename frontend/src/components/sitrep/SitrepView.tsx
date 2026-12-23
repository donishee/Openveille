import { useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Flame,
  GitCompareArrows,
  Link2,
  Radar,
  RefreshCw,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { formatRelativeTime, sanitizeHexColor } from "../../utils/safe";
import { ArchiveRagPanel, PropagationPanel } from "./PropagationAndRagPanels";
import { MonthlyReportPanel, MorningSitrepPanel } from "./MorningSitrepAndMonthlyPanels";
import { SitrepNarrativesPanel } from "./SitrepNarrativesPanel";
import { ClusterCompareModal } from "../desk/ClusterCompareModal";

const SERIES_COLORS = ["#38bdf8", "#f59e0b", "#10b981", "#ec4899", "#ef4444", "#a855f7"];

export function SitrepView() {
  const [subTab, setSubTab] = useState<"overview" | "narratives" | "morning" | "monthly" | "propagation" | "rag">("overview");
  const [hours, setHours] = useState(24);
  const [openCluster, setOpenCluster] = useState<string | null>(null);
  const [compareTarget, setCompareTarget] = useState<{ clusterKey: string; titleHint: string } | null>(null);
  const [aiBrief, setAiBrief] = useState<{
    executive_summary: string;
    theater_highlights: string[];
    weak_signals_assessment: string;
  } | null>(null);

  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const resetAllFilters = useDeskStore((s) => s.resetAllFilters);
  const patchFilters = useDeskStore((s) => s.patchFilters);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const pushToast = useDeskStore((s) => s.pushToast);

  const queryClient = useQueryClient();

  const sitrepQuery = useQuery({
    queryKey: ["sitrep", hours],
    queryFn: ({ signal }) => api.getSitrep(hours, signal),
  });

  const rebuildClustersMut = useMutation({
    mutationFn: () => api.rebuildClusters(),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["sitrep"] });
      pushToast(`Clusters mis à jour : ${res.clusters_created} événements (${res.articles_clustered} dépêches).`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const aiBriefMut = useMutation({
    mutationFn: () => api.generateSitrepBriefAi(hours),
    onSuccess: (res) => {
      setAiBrief(res);
      pushToast("Synthèse exécutive SITREP générée par l'IA.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "warning"),
  });

  const data = sitrepQuery.data;

  const drillIntoTheater = (folderId: number) => {
    resetAllFilters(false);
    patchFilters({ folderId, period: hours <= 24 ? "24h" : hours <= 48 ? "48h" : "7d" });
    setActiveSection("desk");
  };

  const drillIntoArticle = (articleId: number) => {
    setActiveSection("desk");
    selectArticle(articleId);
  };

  return (
    <main className="flex-1 overflow-y-auto p-5 max-w-7xl mx-auto w-full space-y-6">
      {/* En-tête SITREP */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-extrabold text-white flex items-center gap-2">
            <Radar className="h-5 w-5 text-sky-400" aria-hidden="true" />
            Cockpit SITREP &amp; Tendances Stratégiques
          </h1>
          <p className="text-xs text-slate-400 mt-0.5">
            Pression opérationnelle par théâtre, détection de signaux faibles, clusters multi-sources et synthèse IA.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Fenêtre SITREP" className="flex rounded-lg border border-slate-800 bg-slate-900 p-0.5">
            {[12, 24, 48, 168].map((h) => (
              <button
                key={h}
                type="button"
                onClick={() => setHours(h)}
                className={`rounded-md px-2.5 py-1 text-xs font-semibold ${
                  hours === h ? "bg-sky-600 text-white" : "text-slate-300 hover:text-white"
                }`}
              >
                {h === 168 ? "7j" : `${h}h`}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => rebuildClustersMut.mutate()}
            disabled={rebuildClustersMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${rebuildClustersMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
            Recalculer clusters
          </button>

          <button
            type="button"
            onClick={() => aiBriefMut.mutate()}
            disabled={aiBriefMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
          >
            <Sparkles className={`h-3.5 w-3.5 ${aiBriefMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
            Synthèse IA SITREP
          </button>
        </div>
      </div>

      {/* Sous-onglets SITREP V6.3 */}
      <div role="tablist" className="flex flex-wrap gap-1.5 border-b border-slate-800 pb-3">
        {[
          { id: "overview" as const, label: "Vue d'ensemble & Signaux faibles" },
          { id: "narratives" as const, label: "Narratifs" },
          { id: "morning" as const, label: "SITREP Matinal 07h EAT" },
          { id: "monthly" as const, label: "Rapport Mensuel (Word / Excel)" },
          { id: "propagation" as const, label: "Patient Zéro & Propagande" },
          { id: "rag" as const, label: "Interroger mes Archives (RAG)" },
        ].map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={subTab === t.id}
            onClick={() => setSubTab(t.id)}
            className={`rounded-xl px-3.5 py-1.5 text-xs font-bold transition-colors ${
              subTab === t.id
                ? "bg-sky-600 text-white"
                : "border border-slate-800 bg-slate-900 text-slate-300 hover:bg-slate-800 hover:text-white"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {subTab === "narratives" ? (
        <SitrepNarrativesPanel />
      ) : subTab === "morning" ? (
        <MorningSitrepPanel />
      ) : subTab === "monthly" ? (
        <MonthlyReportPanel />
      ) : subTab === "propagation" ? (
        <PropagationPanel hours={hours} />
      ) : subTab === "rag" ? (
        <ArchiveRagPanel />
      ) : (
        <>

      {/* Synthèse IA générée */}
      {aiBrief && (
        <section className="rounded-xl border border-violet-500/40 bg-violet-950/25 p-4 space-y-3">
          <h2 className="text-xs font-bold uppercase tracking-wider text-violet-300 flex items-center gap-1.5">
            <Sparkles className="h-4 w-4" aria-hidden="true" />
            Synthèse Exécutive Assistée par IA ({hours === 168 ? "7 jours" : `${hours}h`})
          </h2>
          <p className="text-sm text-slate-100 leading-relaxed whitespace-pre-line">{aiBrief.executive_summary}</p>
          {aiBrief.theater_highlights.length > 0 && (
            <ul className="list-disc pl-5 space-y-1 text-xs text-slate-200">
              {aiBrief.theater_highlights.map((h, i) => (
                <li key={i}>{h}</li>
              ))}
            </ul>
          )}
          {aiBrief.weak_signals_assessment && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-950/25 px-3 py-2 text-xs text-amber-200">
              <strong>Évaluation Signaux Faibles :</strong> {aiBrief.weak_signals_assessment}
            </div>
          )}
        </section>
      )}

      {sitrepQuery.isLoading || !data ? (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-24 rounded-xl bg-slate-900/60 border border-slate-800 animate-pulse" />
          ))}
        </div>
      ) : (
        <>
          {/* KPIs Exécutifs */}
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
            {[
              { label: "Dépêches période", val: data.kpis.total_period, accent: "text-sky-300" },
              { label: "Alertes prioritaires", val: data.kpis.priority_alerts_count, accent: "text-rose-400" },
              { label: "Clusters multi-sources", val: data.kpis.clusters_count, accent: "text-emerald-400" },
              { label: "Signaux faibles", val: data.kpis.weak_signals_count, accent: "text-amber-400" },
              { label: "Telegram OSINT", val: data.kpis.telegram_period, accent: "text-cyan-400" },
              { label: "Web Feeds", val: data.kpis.web_feed_period, accent: "text-pink-400" },
            ].map((k) => (
              <div key={k.label} className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5">
                <div className="text-[11px] font-medium text-slate-400">{k.label}</div>
                <div className={`mt-1 text-2xl font-extrabold ${k.accent}`}>{k.val}</div>
              </div>
            ))}
          </div>

          {/* Graphique Tendances Multi-Jours + Signaux Faibles */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <section className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="flex items-center justify-between mb-3">
                <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 flex items-center gap-1.5">
                  <TrendingUp className="h-4 w-4 text-sky-400" aria-hidden="true" />
                  Évolution Multi-Jours (14 jours — Flux global &amp; Alertes)
                </h2>
              </div>
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={data.trends.series} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="date" tick={{ fill: "#94a3b8", fontSize: 10 }} tickFormatter={(d) => String(d).slice(5)} />
                    <YAxis tick={{ fill: "#94a3b8", fontSize: 10 }} />
                    <Tooltip
                      contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", borderRadius: 8, fontSize: 12 }}
                    />
                    <Area type="monotone" dataKey="total" name="Total dépêches" stroke="#38bdf8" fill="#38bdf8" fillOpacity={0.2} strokeWidth={2} />
                    <Area type="monotone" dataKey="priority" name="Alertes prioritaires" stroke="#ef4444" fill="#ef4444" fillOpacity={0.25} strokeWidth={2} />
                    {data.trends.top_theaters.slice(0, 3).map((th, idx) => (
                      <Area
                        key={th}
                        type="monotone"
                        dataKey={th}
                        name={th}
                        stroke={SERIES_COLORS[(idx + 1) % SERIES_COLORS.length]}
                        fill="none"
                        strokeWidth={1.5}
                        strokeDasharray="4 2"
                      />
                    ))}
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </section>

            {/* Signaux faibles détectés */}
            <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 flex flex-col">
              <h2 className="text-xs font-bold uppercase tracking-wider text-amber-300 flex items-center gap-1.5 mb-3">
                <Flame className="h-4 w-4" aria-hidden="true" />
                Signaux Faibles &amp; Anomalies de Vélocité
              </h2>
              {data.trends.weak_signals.length === 0 ? (
                <p className="text-xs text-slate-400 my-auto text-center py-6">
                  Aucune accélération anormale détectée par rapport à la moyenne 14 jours.
                </p>
              ) : (
                <ul className="space-y-2.5">
                  {data.trends.weak_signals.map((ws) => (
                    <li
                      key={ws.theater}
                      className={`rounded-lg border p-3 ${
                        ws.severity === "high"
                          ? "border-rose-500/40 bg-rose-950/25"
                          : "border-amber-500/40 bg-amber-950/20"
                      }`}
                    >
                      <div className="flex items-center justify-between text-xs font-bold">
                        <span className="text-slate-100">{ws.theater}</span>
                        <span className={ws.severity === "high" ? "text-rose-300" : "text-amber-300"}>
                          ×{ws.acceleration_ratio}
                        </span>
                      </div>
                      <p className="text-[11px] text-slate-300 mt-1">
                        {ws.volume_24h} dépêche(s) en 24h (moyenne 14j : {ws.avg_daily}/j)
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          {/* Pression par Théâtre + Radar Entités */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 mb-3">
                Pression Opérationnelle par Théâtre (cliquer pour filtrer)
              </h2>
              <div className="space-y-2">
                {data.theaters_pressure.map((th) => {
                  const maxVal = Math.max(1, ...data.theaters_pressure.map((x) => x.count_24h || x.articles_count));
                  const pct = Math.min(100, Math.round(((th.count_24h || th.articles_count) / maxVal) * 100));
                  return (
                    <button
                      key={th.id}
                      type="button"
                      onClick={() => drillIntoTheater(th.id)}
                      className="w-full text-left rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5 hover:border-sky-500/50 transition-colors"
                    >
                      <div className="flex items-center justify-between text-xs mb-1.5">
                        <span className="font-semibold text-slate-100">{th.name}</span>
                        <span className="text-slate-300">
                          <strong>{th.count_24h}</strong> / 24h • {th.articles_count} total
                        </span>
                      </div>
                      <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                        <div className="h-full rounded-full bg-gradient-to-r from-sky-500 to-blue-400" style={{ width: `${pct}%` }} />
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>

            <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 mb-3">
                Radar Cibles &amp; Entités Stratégiques (ouvrir Fiche Cible)
              </h2>
              {data.top_entities.length === 0 ? (
                <p className="text-xs text-slate-400">Aucune entité détectée sur cette période.</p>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {data.top_entities.map((ent) => (
                    <button
                      key={ent.name}
                      type="button"
                      onClick={() => openEntityDossier(ent.name)}
                      className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-950/80 px-3 py-1 text-xs font-semibold text-slate-100 hover:border-sky-500 transition-colors"
                    >
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: sanitizeHexColor(ent.color) }}
                      />
                      <span>{ent.name}</span>
                      <span className="rounded-full bg-slate-800 px-1.5 py-0.2 text-[10px] text-sky-300">
                        {ent.count}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </section>
          </div>

          {/* Clusters Multi-Sources + Alertes Prioritaires */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-300 flex items-center gap-1.5 mb-3">
                <Link2 className="h-4 w-4" aria-hidden="true" />
                Événements Corroborés (Clusters Persistants)
              </h2>
              {data.clusters.length === 0 ? (
                <p className="text-xs text-slate-400">Aucun cluster multi-sources actif sur cette fenêtre.</p>
              ) : (
                <div className="space-y-2">
                  {data.clusters.map((c) => {
                    const isOpen = openCluster === c.cluster_key;
                    return (
                      <div key={c.cluster_key} className="rounded-lg border border-slate-800 bg-slate-950/70">
                        <div className="flex items-start justify-between gap-2 p-3">
                          <button
                            type="button"
                            onClick={() => setOpenCluster(isOpen ? null : c.cluster_key)}
                            aria-expanded={isOpen}
                            className="flex-1 min-w-0 flex items-start justify-between gap-2 text-left"
                          >
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-1.5 mb-1">
                                <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-bold text-emerald-300">
                                  {c.sources_count} sources • {c.article_count} dépêches
                                </span>
                                {c.is_weak_signal === 1 && (
                                  <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-bold text-amber-300">
                                    Signal faible
                                  </span>
                                )}
                                {c.theater && <span className="text-[10px] text-slate-400">{c.theater}</span>}
                              </div>
                              <p className="text-xs font-semibold text-slate-100">{c.title}</p>
                            </div>
                            {isOpen ? (
                              <ChevronDown className="h-4 w-4 text-slate-400 shrink-0 mt-0.5" aria-hidden="true" />
                            ) : (
                              <ChevronRight className="h-4 w-4 text-slate-400 shrink-0 mt-0.5" aria-hidden="true" />
                            )}
                          </button>

                          <button
                            type="button"
                            onClick={() => setCompareTarget({ clusterKey: c.cluster_key, titleHint: c.title })}
                            className="shrink-0 inline-flex items-center gap-1 rounded border border-[#4c90f0]/45 bg-[#162436] px-2 py-1 text-[11px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#1b314d] hover:text-white transition-colors"
                          >
                            <GitCompareArrows className="h-3 w-3" aria-hidden="true" />
                            Comparer les sources
                          </button>
                        </div>
                        {isOpen && (
                          <ul className="border-t border-slate-800 px-3 py-2 space-y-1.5">
                            {c.articles.map((art) => (
                              <li key={art.id} className="text-xs">
                                <button
                                  type="button"
                                  onClick={() => drillIntoArticle(art.id)}
                                  className="text-left text-slate-200 hover:text-sky-300 hover:underline"
                                >
                                  <strong className="text-emerald-300">[{art.source_name}]</strong> {art.title}
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h2 className="text-xs font-bold uppercase tracking-wider text-rose-300 flex items-center gap-1.5 mb-3">
                <AlertTriangle className="h-4 w-4" aria-hidden="true" />
                Alertes Prioritaires Récentes
              </h2>
              {data.priority_alerts.length === 0 ? (
                <p className="text-xs text-slate-400">Aucune alerte prioritaire sur cette période.</p>
              ) : (
                <ul className="space-y-2">
                  {data.priority_alerts.map((al) => (
                    <li key={`${al.id}-${al.tag_name}`} className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
                      <button
                        type="button"
                        onClick={() => drillIntoArticle(al.id)}
                        className="w-full text-left"
                      >
                        <div className="flex items-center justify-between gap-2 text-[10px] mb-1">
                          <span
                            className="rounded-full px-2 py-0.2 font-bold text-white"
                            style={{ backgroundColor: sanitizeHexColor(al.tag_color, "#ef4444") }}
                          >
                            #{al.tag_name}
                          </span>
                          <span className="text-slate-400">
                            {al.source_name} • {formatRelativeTime(al.published_at)}
                          </span>
                        </div>
                        <p className="text-xs font-semibold text-slate-100 hover:text-sky-300">{al.title}</p>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      )}
        </>
      )}

      <ClusterCompareModal
        open={Boolean(compareTarget)}
        onClose={() => setCompareTarget(null)}
        clusterKey={compareTarget?.clusterKey}
        titleHint={compareTarget?.titleHint}
        onSelectArticle={(articleId) => {
          setCompareTarget(null);
          drillIntoArticle(articleId);
        }}
      />
    </main>
  );
}

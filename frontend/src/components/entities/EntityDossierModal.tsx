import { useState } from "react";
import { BellRing, Flame, Network, Newspaper } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { formatRelativeTime, sanitizeHexColor } from "../../utils/safe";
import { ModalDialog } from "../ui/ModalDialog";

export function EntityDossierModal() {
  const activeEntityDossier = useDeskStore((s) => s.activeEntityDossier);
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const resetAllFilters = useDeskStore((s) => s.resetAllFilters);
  const patchFilters = useDeskStore((s) => s.patchFilters);
  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  const [days, setDays] = useState(14);

  const watchMut = useMutation({
    mutationFn: (canonicalName: string) =>
      api.upsertEntityWatchRule({
        canonical_name: canonicalName,
        is_active: true,
        min_mentions_24h: 4,
        min_velocity_ratio: 2.0,
        min_distinct_sources: 2,
        cooldown_hours: 6,
      }),
    onSuccess: (_res, canonicalName) => {
      queryClient.invalidateQueries({ queryKey: ["entity-watch-rules"] });
      pushToast(`Alerte pic Telegram activée pour « ${canonicalName} ».`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const dossierQuery = useQuery({
    queryKey: ["entity-dossier", activeEntityDossier, days],
    enabled: Boolean(activeEntityDossier),
    queryFn: () => api.getEntityDossier(activeEntityDossier!, days),
  });

  const d = dossierQuery.data;

  return (
    <ModalDialog
      open={Boolean(activeEntityDossier)}
      onClose={() => openEntityDossier(null)}
      title={d ? `Fiche Cible — ${d.canonical_name}` : `Fiche Cible — ${activeEntityDossier || ""}`}
      subtitle={d ? `${d.category}${d.entity_role ? ` • ${d.entity_role}` : ""}` : "Chargement du dossier..."}
      maxWidthClass="w-full max-w-4xl"
    >
      {dossierQuery.isError ? (
        <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-5 text-center space-y-3">
          <p className="text-sm font-semibold text-rose-200">
            Impossible de charger la fiche cible : {(dossierQuery.error as Error)?.message || "Erreur inconnue"}
          </p>
          <button
            type="button"
            onClick={() => dossierQuery.refetch()}
            className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-100 hover:bg-slate-700"
          >
            Réessayer
          </button>
        </div>
      ) : dossierQuery.isLoading || !d ? (
        <div className="h-48 animate-pulse rounded-xl bg-slate-800/50" />
      ) : (
        <div className="space-y-5">
          {/* KPIs + sélecteur fenêtre */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-2">
              <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs">
                <span className="text-slate-400 block text-[10px]">24 dernières heures</span>
                <strong className="text-lg text-sky-300">{d.mentions_24h}</strong>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs">
                <span className="text-slate-400 block text-[10px]">Total ({days}j)</span>
                <strong className="text-lg text-slate-100">{d.total_mentions}</strong>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs">
                <span className="text-slate-400 block text-[10px]">Vélocité</span>
                <strong className={`text-lg ${d.is_surging ? "text-rose-400" : "text-emerald-300"}`}>
                  ×{d.velocity_score}
                </strong>
              </div>
              {d.is_surging && (
                <div className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-950/40 px-3 py-2 text-xs font-bold text-rose-300">
                  <Flame className="h-4 w-4" aria-hidden="true" />
                  Pic d'activité détecté
                </div>
              )}
            </div>

            <div className="flex items-center gap-2">
              {[7, 14, 30].map((v) => (
                <button
                  key={v}
                  type="button"
                  onClick={() => setDays(v)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-semibold ${
                    days === v ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300"
                  }`}
                >
                  {v}j
                </button>
              ))}
              <button
                type="button"
                onClick={() => watchMut.mutate(d.canonical_name)}
                disabled={watchMut.isPending}
                className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-xs font-semibold text-rose-200 hover:bg-rose-500/25 disabled:opacity-50"
              >
                <BellRing className="h-3.5 w-3.5" aria-hidden="true" />
                Alerte pic
              </button>
              <button
                type="button"
                onClick={() => {
                  resetAllFilters(false);
                  patchFilters({ entity: d.canonical_name, period: "30d" });
                  openEntityDossier(null);
                  setActiveSection("desk");
                }}
                className="rounded-lg bg-sky-600 px-3 py-1 text-xs font-semibold text-white hover:bg-sky-500"
              >
                Filtrer sur le Desk
              </button>
            </div>
          </div>

          {/* Courbe Timeline */}
          <section className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 mb-2">
              Chronologie des mentions ({days} jours)
            </h2>
            <div className="h-44 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={d.timeline} margin={{ top: 5, right: 8, left: -20, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="date" tick={{ fill: "#94a3b8", fontSize: 10 }} tickFormatter={(x) => String(x).slice(5)} />
                  <YAxis allowDecimals={false} tick={{ fill: "#94a3b8", fontSize: 10 }} />
                  <Tooltip contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", borderRadius: 8, fontSize: 12 }} />
                  <Bar dataKey="count" name="Mentions" fill={sanitizeHexColor(d.color)} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </section>

          {/* Co-occurrences & Top Sources */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
            <section className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 flex items-center gap-1.5 mb-2.5">
                <Network className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
                Entités co-occurrentes (pivoter en 1 clic)
              </h2>
              {d.co_occurrences.length === 0 ? (
                <p className="text-xs text-slate-400">Aucune co-occurrence enregistrée.</p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {d.co_occurrences.map((co) => (
                    <button
                      key={co.name}
                      type="button"
                      onClick={() => openEntityDossier(co.name)}
                      className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-100 hover:border-sky-500"
                    >
                      <span className="h-2 w-2 rounded-full" style={{ backgroundColor: sanitizeHexColor(co.color) }} />
                      {co.name} <span className="text-sky-300 font-bold">({co.count})</span>
                    </button>
                  ))}
                </div>
              )}
            </section>

            <section className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 mb-2.5">
                Principales sources citant cette cible
              </h2>
              {d.top_sources.length === 0 ? (
                <p className="text-xs text-slate-400">Aucune source récente.</p>
              ) : (
                <ul className="space-y-1 text-xs">
                  {d.top_sources.map((s) => (
                    <li key={s.source} className="flex items-center justify-between text-slate-300">
                      <span className="truncate">{s.source}</span>
                      <span className="font-bold text-sky-300">{s.count}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          {/* Dépêches récentes */}
          <section className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 flex items-center gap-1.5 mb-2.5">
              <Newspaper className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
              Dépêches associées ({d.recent_articles.length})
            </h2>
            <ul className="divide-y divide-slate-800/70">
              {d.recent_articles.map((art) => (
                <li key={art.id} className="py-2">
                  <button
                    type="button"
                    onClick={() => {
                      openEntityDossier(null);
                      setActiveSection("desk");
                      selectArticle(art.id);
                    }}
                    className="w-full text-left group"
                  >
                    <div className="flex items-center justify-between gap-2 text-[11px] text-slate-400">
                      <span className="font-semibold text-sky-300">{art.source_name}</span>
                      <span>{formatRelativeTime(art.published_at)}</span>
                    </div>
                    <p className="text-xs font-semibold text-slate-100 group-hover:text-sky-300 mt-0.5">{art.title}</p>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
    </ModalDialog>
  );
}

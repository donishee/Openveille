import { useState } from "react";
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  CheckCircle2,
  Clock,
  History,
  PauseCircle,
  Power,
  RefreshCw,
  RotateCcw,
  Wrench,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { SourceItem } from "../../types/api";
import { formatRelativeTime } from "../../utils/safe";
import { ModalDialog } from "../ui/ModalDialog";

const STATUS_META: Record<
  string,
  { label: string; badgeClass: string; icon: typeof CheckCircle2 }
> = {
  healthy: {
    label: "Saine",
    badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    icon: CheckCircle2,
  },
  auto_healed: {
    label: "Réparée (Auto-Heal)",
    badgeClass: "border-amber-500/40 bg-amber-500/15 text-amber-200",
    icon: Wrench,
  },
  degraded: {
    label: "Dégradée",
    badgeClass: "border-orange-500/40 bg-orange-500/15 text-orange-300",
    icon: AlertTriangle,
  },
  silent: {
    label: "Silencieuse (>7j)",
    badgeClass: "border-purple-500/40 bg-purple-500/15 text-purple-300",
    icon: Clock,
  },
  blocked: {
    label: "Bloquée / Morte",
    badgeClass: "border-rose-500/40 bg-rose-500/15 text-rose-300",
    icon: AlertOctagon,
  },
  circuit_open: {
    label: "Coupe-circuit",
    badgeClass: "border-red-600/60 bg-red-950/60 text-red-200",
    icon: PauseCircle,
  },
  disabled: {
    label: "Désactivée",
    badgeClass: "border-slate-700 bg-slate-900 text-slate-400",
    icon: Power,
  },
  unknown: {
    label: "Non testée",
    badgeClass: "border-slate-700 bg-slate-900 text-slate-300",
    icon: Activity,
  },
};

export function SourcesHealthPanel() {
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [historySource, setHistorySource] = useState<SourceItem | null>(null);
  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  const healthQuery = useQuery({
    queryKey: ["sources-health", statusFilter],
    queryFn: ({ signal }) => api.getSourcesHealth(statusFilter, undefined, signal),
    refetchInterval: 45_000,
  });

  const historyQuery = useQuery({
    queryKey: ["source-health-history", historySource?.id],
    enabled: Boolean(historySource),
    queryFn: () => api.getSourceHealthHistory(historySource!.id, 40),
  });

  const invalidateAll = () => {
    queryClient.invalidateQueries({ queryKey: ["sources-health"] });
    queryClient.invalidateQueries({ queryKey: ["sources"] });
    queryClient.invalidateQueries({ queryKey: ["stats"] });
  };

  const recheckAllMut = useMutation({
    mutationFn: () => api.recheckFailingSources(),
    onSuccess: (res) => {
      invalidateAll();
      pushToast(
        `Re-test terminé : ${res.checked} testée(s), ${res.recovered} rétablie(s), ${res.still_failing} toujours en échec (+${res.added_total} dépêches).`,
        res.still_failing === 0 ? "success" : "warning"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const resetCircuitMut = useMutation({
    mutationFn: (id: number) => api.resetSourceCircuit(id),
    onSuccess: (res) => {
      invalidateAll();
      pushToast(res.message, res.error ? "warning" : "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const toggleMut = useMutation({
    mutationFn: (id: number) => api.toggleSource(id),
    onSuccess: () => {
      invalidateAll();
      pushToast("État d'activation de la source mis à jour.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const data = healthQuery.data;
  const kpis = data?.kpis;
  const rows = data?.sources ?? [];
  const failingMonitors = data?.failing_monitors ?? [];

  const cards = [
    {
      key: "all",
      label: "Toutes les sources",
      value: kpis?.total ?? 0,
      tone: "border-slate-700 bg-slate-900/80 text-slate-100",
    },
    {
      key: "healthy",
      label: "Saines",
      value: kpis?.healthy ?? 0,
      tone: "border-emerald-500/30 bg-emerald-950/20 text-emerald-300",
    },
    {
      key: "auto_healed",
      label: "Réparées Auto-Heal",
      value: kpis?.auto_healed ?? 0,
      tone: "border-amber-500/30 bg-amber-950/20 text-amber-200",
    },
    {
      key: "failing",
      label: "Bloquées / Dégradées",
      value: (kpis?.blocked ?? 0) + (kpis?.circuit_open ?? 0) + (kpis?.degraded ?? 0),
      tone: "border-rose-500/40 bg-rose-950/25 text-rose-300",
    },
    {
      key: "silent",
      label: "Silencieuses (>7j)",
      value: kpis?.silent ?? 0,
      tone: "border-purple-500/30 bg-purple-950/20 text-purple-300",
    },
  ];

  return (
    <div className="space-y-4">
      {/* KPIs cliquables + bouton action globale */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 flex-1">
          {cards.map((c) => {
            const active = statusFilter === c.key;
            return (
              <button
                key={c.key}
                type="button"
                onClick={() => setStatusFilter(c.key)}
                className={`rounded-xl border p-3 text-left transition-all ${c.tone} ${
                  active ? "ring-2 ring-sky-400" : "hover:brightness-110"
                }`}
              >
                <div className="text-[11px] opacity-80">{c.label}</div>
                <div className="text-2xl font-extrabold mt-0.5">{c.value}</div>
              </button>
            );
          })}
        </div>

        <button
          type="button"
          onClick={() => recheckAllMut.mutate()}
          disabled={recheckAllMut.isPending}
          className="inline-flex items-center gap-2 rounded-xl bg-sky-600 px-3.5 py-2.5 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-50 shrink-0"
        >
          <RefreshCw className={`h-4 w-4 ${recheckAllMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
          Retester les sources en erreur
        </button>
      </div>

      {/* Moniteurs Pages/PDF en erreur */}
      {failingMonitors.length > 0 && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-950/20 p-3.5 space-y-1.5">
          <div className="text-xs font-bold text-amber-200 flex items-center gap-1.5">
            <AlertTriangle className="h-4 w-4" aria-hidden="true" />
            {failingMonitors.length} moniteur(s) de pages officielles / PDF en erreur
          </div>
          <ul className="space-y-1 text-[11px] text-amber-100/90">
            {failingMonitors.map((m) => (
              <li key={m.id} className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold">{m.name}</span>
                <span className="text-rose-300 truncate max-w-xl">{m.last_error}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Tableau Santé des sources */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/75 overflow-x-auto">
        {healthQuery.isLoading ? (
          <div className="p-8 text-center text-xs text-slate-400">Chargement du diagnostic santé...</div>
        ) : rows.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-400">Aucune source dans cette catégorie de santé.</div>
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-3">Source</th>
                <th scope="col" className="px-4 py-3">État</th>
                <th scope="col" className="px-4 py-3">HTTP / Latence</th>
                <th scope="col" className="px-4 py-3">Diagnostic / Auto-Heal</th>
                <th scope="col" className="px-4 py-3">Activité</th>
                <th scope="col" className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {rows.map((src) => {
                const eff = src.effective_health_status || "unknown";
                const meta = STATUS_META[eff] || STATUS_META.unknown;
                const Icon = meta.icon;
                return (
                  <tr key={src.id} className={!src.is_active ? "opacity-55" : ""}>
                    <td className="px-4 py-2.5 max-w-[220px]">
                      <div className="font-semibold text-slate-100 truncate">{src.name}</div>
                      <div className="text-[10px] text-slate-400 truncate">{src.feed_url}</div>
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${meta.badgeClass}`}
                      >
                        <Icon className="h-3 w-3" aria-hidden="true" />
                        {meta.label}
                      </span>
                      {src.consecutive_errors > 0 && (
                        <div className="text-[10px] text-rose-300 mt-0.5">
                          {src.consecutive_errors} erreur(s) consécutive(s)
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap text-[11px] text-slate-300">
                      <div>HTTP : <strong>{src.last_http_status ?? "—"}</strong></div>
                      <div className="text-slate-400">
                        {src.last_latency_ms != null ? `${src.last_latency_ms} ms` : "—"}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 max-w-sm">
                      {src.last_error ? (
                        <div className="text-[11px] text-rose-300 break-words">{src.last_error}</div>
                      ) : eff === "auto_healed" ? (
                        <div className="text-[11px] text-amber-200">
                          {src.auto_heal_reason || "Secours Google News actif"}{" "}
                          <span className="text-amber-400 font-bold">({src.auto_heal_count ?? 1}×)</span>
                        </div>
                      ) : eff === "silent" ? (
                        <div className="text-[11px] text-purple-300">
                          Aucun article ingéré depuis plus de 7 jours (vérifier le flux).
                        </div>
                      ) : (
                        <span className="text-[11px] text-slate-400">Flux nominal</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap text-[11px] text-slate-300">
                      <div>24h : <strong>{src.articles_24h}</strong> / Total : {src.articles_count}</div>
                      <div className="text-[10px] text-slate-400">
                        Dernier poll : {src.last_polled_at ? formatRelativeTime(src.last_polled_at) : "jamais"}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-right whitespace-nowrap space-x-1.5">
                      <button
                        type="button"
                        onClick={() => resetCircuitMut.mutate(src.id)}
                        disabled={resetCircuitMut.isPending}
                        title="Réarmer le coupe-circuit et retester immédiatement"
                        className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/10 px-2 py-1 text-[11px] font-semibold text-sky-200 hover:bg-sky-500/20 disabled:opacity-50"
                      >
                        <RotateCcw className="h-3 w-3" aria-hidden="true" />
                        {eff === "circuit_open" ? "Réarmer" : "Tester"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setHistorySource(src)}
                        title="Voir l'historique de santé (14 jours)"
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                      >
                        <History className="h-3 w-3" aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        onClick={() => toggleMut.mutate(src.id)}
                        title={src.is_active ? "Désactiver cette source" : "Réactiver cette source"}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                      >
                        <Power className="h-3 w-3" aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Modale historique santé d'une source */}
      <ModalDialog
        open={Boolean(historySource)}
        onClose={() => setHistorySource(null)}
        title={`Historique santé — ${historySource?.name || ""}`}
        subtitle="Événements de collecte, pannes et réparations Auto-Heal (14 derniers jours)"
        maxWidthClass="w-full max-w-2xl"
      >
        {historyQuery.isLoading ? (
          <div className="p-6 text-center text-xs text-slate-400">Chargement de l'historique...</div>
        ) : (historyQuery.data ?? []).length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-400">
            Aucun événement d'anomalie ou de transition enregistré sur les 14 derniers jours.
          </div>
        ) : (
          <ul className="divide-y divide-slate-800 text-xs max-h-96 overflow-y-auto">
            {(historyQuery.data ?? []).map((ev) => {
              const meta = STATUS_META[ev.status] || STATUS_META.unknown;
              return (
                <li key={ev.id} className="py-2.5 flex items-start justify-between gap-3">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${meta.badgeClass}`}>
                        {meta.label}
                      </span>
                      {ev.http_status && <span className="text-[10px] text-slate-400">HTTP {ev.http_status}</span>}
                      {ev.latency_ms != null && <span className="text-[10px] text-slate-400">{ev.latency_ms} ms</span>}
                      {ev.articles_added > 0 && (
                        <span className="text-[10px] text-emerald-300 font-semibold">+{ev.articles_added} dépêches</span>
                      )}
                    </div>
                    <p className="text-[11px] text-slate-300">{ev.detail || "—"}</p>
                  </div>
                  <span className="text-[10px] text-slate-400 whitespace-nowrap">
                    {formatRelativeTime(ev.created_at)}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </ModalDialog>
    </div>
  );
}

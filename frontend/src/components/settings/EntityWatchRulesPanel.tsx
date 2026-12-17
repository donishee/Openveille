import { useState } from "react";
import { BellRing, Flame, Play, Plus, Radar, Trash2 } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { formatRelativeTime, sanitizeHexColor } from "../../utils/safe";

export function EntityWatchRulesPanel() {
  const [selectedEntity, setSelectedEntity] = useState("");
  const [minMentions, setMinMentions] = useState(4);
  const [minVelocity, setMinVelocity] = useState(2.0);
  const [minSources, setMinSources] = useState(2);
  const [cooldownHours, setCooldownHours] = useState(6);

  const pushToast = useDeskStore((s) => s.pushToast);
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const queryClient = useQueryClient();

  const rulesQuery = useQuery({
    queryKey: ["entity-watch-rules"],
    queryFn: () => api.getEntityWatchRules(),
  });

  const directoryQuery = useQuery({
    queryKey: ["entities-directory", 14],
    queryFn: () => api.getEntitiesDirectory(14),
  });

  const saveMut = useMutation({
    mutationFn: () =>
      api.upsertEntityWatchRule({
        canonical_name: selectedEntity.trim(),
        is_active: true,
        min_mentions_24h: Number(minMentions),
        min_velocity_ratio: Number(minVelocity),
        min_distinct_sources: Number(minSources),
        cooldown_hours: Number(cooldownHours),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["entity-watch-rules"] });
      pushToast(`Surveillance pic Telegram activée pour « ${selectedEntity.trim()} ».`, "success");
      setSelectedEntity("");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const toggleMut = useMutation({
    mutationFn: (r: { canonical_name: string; is_active: boolean; min_mentions_24h: number; min_velocity_ratio: number; min_distinct_sources: number; cooldown_hours: number }) =>
      api.upsertEntityWatchRule({
        canonical_name: r.canonical_name,
        is_active: !r.is_active,
        min_mentions_24h: r.min_mentions_24h,
        min_velocity_ratio: r.min_velocity_ratio,
        min_distinct_sources: r.min_distinct_sources,
        cooldown_hours: r.cooldown_hours,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["entity-watch-rules"] }),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.deleteEntityWatchRule(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["entity-watch-rules"] });
      pushToast("Surveillance cible supprimée.", "info");
    },
  });

  const evalMut = useMutation({
    mutationFn: (dryRun: boolean) => api.evaluateEntityWatchRules(dryRun),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["entity-watch-rules"] });
      if (res.dry_run) {
        pushToast(
          `Simulation : ${res.triggered_count}/${res.rules_evaluated} cible(s) en pic détectée(s)` +
            (res.skipped_cooldown.length > 0 ? ` (${res.skipped_cooldown.length} en cooldown).` : "."),
          res.triggered_count > 0 ? "warning" : "info"
        );
      } else {
        pushToast(
          `Évaluation exécutée : ${res.alerts_sent} alerte(s) diffusée(s) sur ${res.triggered_count} pic(s).`,
          res.alerts_sent > 0 ? "success" : "info"
        );
      }
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const rules = rulesQuery.data ?? [];
  const directory = directoryQuery.data ?? [];

  return (
    <div className="space-y-4">
      {/* Formulaire d'ajout rapide */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-bold text-slate-100 flex items-center gap-2">
              <Radar className="h-4 w-4 text-rose-400" aria-hidden="true" />
              Surveillance automatique des pics par cible (Telegram / Email / Webhook)
            </h2>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Déclenche une alerte dès qu&apos;une personnalité, faction, lieu ou infrastructure connaît un pic anormal sur 24h par rapport à sa moyenne exacte sur 14 jours (corroborée par plusieurs sources).
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => evalMut.mutate(true)}
              disabled={evalMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
              Simuler
            </button>
            <button
              type="button"
              onClick={() => evalMut.mutate(false)}
              disabled={evalMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-rose-500 disabled:opacity-50"
            >
              <BellRing className="h-3.5 w-3.5" aria-hidden="true" />
              Évaluer &amp; alerter
            </button>
          </div>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (selectedEntity.trim()) saveMut.mutate();
          }}
          className="grid grid-cols-1 md:grid-cols-6 gap-2.5 items-end"
        >
          <div className="md:col-span-2">
            <label htmlFor="watch-entity-select" className="block text-[11px] font-semibold text-slate-300 mb-1">
              Cible canonique (inclut noms avec « / »)
            </label>
            <input
              id="watch-entity-select"
              list="sdat-canonical-entities"
              value={selectedEntity}
              onChange={(e) => setSelectedEntity(e.target.value)}
              placeholder="Ex: Houthis / Ansar Allah, Djibouti, Port de Doraleh..."
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            />
            <datalist id="sdat-canonical-entities">
              {directory.map((ent) => (
                <option key={ent.canonical_name} value={ent.canonical_name} />
              ))}
            </datalist>
          </div>

          <div>
            <label htmlFor="watch-min-mentions" className="block text-[11px] font-semibold text-slate-300 mb-1">
              Min. mentions / 24h
            </label>
            <input
              id="watch-min-mentions"
              type="number"
              min={1}
              max={200}
              value={minMentions}
              onChange={(e) => setMinMentions(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
            />
          </div>

          <div>
            <label htmlFor="watch-min-vel" className="block text-[11px] font-semibold text-slate-300 mb-1">
              Vélocité min. (×)
            </label>
            <input
              id="watch-min-vel"
              type="number"
              step="0.2"
              min={1}
              max={50}
              value={minVelocity}
              onChange={(e) => setMinVelocity(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
            />
          </div>

          <div>
            <label htmlFor="watch-min-src" className="block text-[11px] font-semibold text-slate-300 mb-1">
              Sources min. / Cooldown (h)
            </label>
            <div className="flex gap-1.5">
              <input
                id="watch-min-src"
                type="number"
                min={1}
                max={50}
                value={minSources}
                onChange={(e) => setMinSources(Number(e.target.value))}
                title="Nombre minimum de sources distinctes"
                className="w-1/2 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-white"
              />
              <input
                type="number"
                min={1}
                max={168}
                value={cooldownHours}
                onChange={(e) => setCooldownHours(Number(e.target.value))}
                title="Heures de pause anti-spam entre deux alertes"
                className="w-1/2 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-white"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={!selectedEntity.trim() || saveMut.isPending}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Surveiller
          </button>
        </form>
      </section>

      {/* Liste des cibles surveillées */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/75 overflow-x-auto">
        {rulesQuery.isLoading ? (
          <div className="p-6 text-center text-xs text-slate-400">Chargement des cibles surveillées...</div>
        ) : rules.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-400">
            Aucune cible surveillée pour l&apos;instant. Sélectionnez une cible ci-dessus ou depuis sa Fiche Cible pour activer les alertes de pics.
          </div>
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-3">Cible</th>
                <th scope="col" className="px-4 py-3">Activité temps réel (24h vs 14j)</th>
                <th scope="col" className="px-4 py-3">Seuils d&apos;alerte</th>
                <th scope="col" className="px-4 py-3">Dernière alerte</th>
                <th scope="col" className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {rules.map((r) => (
                <tr key={r.id} className={!r.is_active ? "opacity-55" : ""}>
                  <td className="px-4 py-2.5">
                    <button
                      type="button"
                      onClick={() => openEntityDossier(r.canonical_name)}
                      className="flex items-center gap-2 text-left group"
                    >
                      <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ backgroundColor: sanitizeHexColor(r.color) }} />
                      <div>
                        <div className="font-bold text-slate-100 group-hover:text-sky-300 flex items-center gap-1.5">
                          {r.canonical_name}
                          {r.is_surging_now && (
                            <span className="inline-flex items-center gap-0.5 rounded-full bg-rose-500/20 border border-rose-500/40 px-1.5 py-0.5 text-[10px] text-rose-300">
                              <Flame className="h-3 w-3" aria-hidden="true" /> PIC
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] text-slate-400">
                          {r.category}{r.entity_role ? ` • ${r.entity_role}` : ""}
                        </div>
                      </div>
                    </button>
                  </td>
                  <td className="px-4 py-2.5 whitespace-nowrap">
                    <div>
                      <strong className="text-sky-300">{r.mentions_24h}</strong> / 24h{" "}
                      <span className="text-slate-400">(moy. {r.avg_daily_14d}/j)</span>
                    </div>
                    <div className="text-[10px] text-slate-400">
                      Vélocité : <strong className={r.is_surging_now ? "text-rose-400" : "text-emerald-300"}>×{r.velocity_ratio}</strong> •{" "}
                      {r.distinct_sources} source(s) distincte(s)
                    </div>
                  </td>
                  <td className="px-4 py-2.5 text-[11px] text-slate-300 whitespace-nowrap">
                    ≥ {r.min_mentions_24h} mentions • ≥ ×{r.min_velocity_ratio} • ≥ {r.min_distinct_sources} src • pause {r.cooldown_hours}h
                  </td>
                  <td className="px-4 py-2.5 text-[11px] text-slate-400 whitespace-nowrap">
                    {r.last_alert_at ? formatRelativeTime(r.last_alert_at) : "Aucune"}
                  </td>
                  <td className="px-4 py-2.5 text-right whitespace-nowrap space-x-1.5">
                    <button
                      type="button"
                      onClick={() => toggleMut.mutate(r)}
                      className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                    >
                      {r.is_active ? "Pause" : "Activer"}
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteMut.mutate(r.id)}
                      aria-label="Supprimer la règle de surveillance cible"
                      className="inline-flex items-center rounded-lg border border-rose-500/30 bg-rose-950/20 p-1.5 text-rose-300 hover:bg-rose-950/50"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

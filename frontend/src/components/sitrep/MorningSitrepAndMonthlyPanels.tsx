import { useEffect, useState } from "react";
import {
  Calendar,
  Clock,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Map as MapIcon,
  Send,
  Sparkles,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { formatRelativeTime } from "../../utils/safe";

export function MorningSitrepPanel() {
  const [enabled, setEnabled] = useState(false);
  const [hourEat, setHourEat] = useState(7);
  const [periodHours, setPeriodHours] = useState(24);
  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  const settingsQuery = useQuery({
    queryKey: ["morning-sitrep-settings"],
    queryFn: () => api.getMorningSitrepSettings(),
  });

  const archivesQuery = useQuery({
    queryKey: ["morning-sitrep-archives"],
    queryFn: () => api.getMorningSitrepArchives(25),
  });

  useEffect(() => {
    if (settingsQuery.data) {
      setEnabled(settingsQuery.data.enabled);
      setHourEat(settingsQuery.data.hour_eat);
      setPeriodHours(settingsQuery.data.period_hours);
    }
  }, [settingsQuery.data]);

  const saveMut = useMutation({
    mutationFn: () => api.updateMorningSitrepSettings({ enabled, hour_eat: hourEat, period_hours: periodHours }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["morning-sitrep-settings"] });
      pushToast(`Planification SITREP Matinal enregistrée (${String(hourEat).padStart(2, "0")}h00 EAT).`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const genMut = useMutation({
    mutationFn: () => api.generateMorningSitrepNow(periodHours, true),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["morning-sitrep-archives"] });
      pushToast(
        `SITREP ${res.ref_code} généré (${res.sent_channels_count} canal/canaux diffusé(s)).`,
        "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const archives = archivesQuery.data ?? [];
  const latest = archives[0] ?? null;

  return (
    <div className="space-y-5">
      {/* Planification & déclenchement */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-bold text-slate-100 flex items-center gap-2">
              <Clock className="h-4 w-4 text-sky-400" aria-hidden="true" />
              SITREP Automatique du Matin (Heure de Djibouti — EAT = UTC+3)
            </h2>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Synthèse 24h + carte tactique PNG 100 % offline + signaux faibles + pics cibles. Distinct de la Revue de Presse SDAT (cochez « Recevoir le SITREP automatique 07h » sur vos canaux dans <em>Alertes</em>).
            </p>
          </div>
          <button
            type="button"
            onClick={() => genMut.mutate()}
            disabled={genMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
            {genMut.isPending ? "Génération en cours..." : "Générer & diffuser maintenant"}
          </button>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            saveMut.mutate();
          }}
          className="flex flex-wrap items-end gap-4 pt-1"
        >
          <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer pb-1.5">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="accent-sky-500"
            />
            <span>Activer l&apos;envoi automatique quotidien</span>
          </label>

          <div>
            <label htmlFor="sitrep-hour-eat" className="block text-[11px] font-semibold text-slate-300 mb-1">
              Heure locale (EAT)
            </label>
            <select
              id="sitrep-hour-eat"
              value={hourEat}
              onChange={(e) => setHourEat(Number(e.target.value))}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            >
              {Array.from({ length: 24 }).map((_, h) => (
                <option key={h} value={h}>
                  {String(h).padStart(2, "0")}h00 EAT
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="sitrep-period" className="block text-[11px] font-semibold text-slate-300 mb-1">
              Fenêtre couverte
            </label>
            <select
              id="sitrep-period"
              value={periodHours}
              onChange={(e) => setPeriodHours(Number(e.target.value))}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            >
              <option value={12}>12 dernières heures</option>
              <option value={24}>24 dernières heures (recommandé)</option>
              <option value={48}>48 dernières heures</option>
            </select>
          </div>

          <button
            type="submit"
            disabled={saveMut.isPending}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
          >
            Enregistrer l&apos;horaire
          </button>
        </form>
      </section>

      {/* Aperçu dernier SITREP & Carte PNG générée */}
      {latest && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-sky-300 flex items-center gap-1.5">
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                Dernier SITREP archivé ({latest.ref_code})
              </h3>
              <a
                href={`/api/sitrep/morning/${latest.id}/html`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-sky-300 hover:bg-slate-700"
              >
                Ouvrir A4 <ExternalLink className="h-3 w-3" aria-hidden="true" />
              </a>
            </div>
            <p className="text-xs text-slate-200 whitespace-pre-line leading-relaxed">
              {latest.summary?.executive_summary || "Synthèse disponible dans la fiche A4."}
            </p>
            <div className="text-[11px] text-slate-400">
              Date EAT : <strong>{latest.sitrep_date_eat}</strong> • Fenêtre {latest.period_hours}h • Diffusé sur{" "}
              <strong>{latest.sent_channels_count}</strong> canal/canaux
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="text-[11px] font-semibold text-slate-400 flex items-center gap-1.5">
              <MapIcon className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
              Carte tactique PNG offline embarquée (Telegram / Email)
            </div>
            <a href={`/api/sitrep/morning/${latest.id}/map.png`} target="_blank" rel="noopener noreferrer">
              <img
                src={`/api/sitrep/morning/${latest.id}/map.png`}
                alt={`Carte tactique ${latest.ref_code}`}
                className="w-full rounded-lg border border-slate-800 bg-slate-950"
              />
            </a>
          </div>
        </section>
      )}

      {/* Historique des éditions SITREP */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/75 overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-800 text-xs font-bold text-slate-200">
          Archives SITREP Matinaux ({archives.length})
        </div>
        {archives.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-400">
            Aucun SITREP matinal généré pour l&apos;instant. Cliquez sur « Générer &amp; diffuser maintenant » pour créer le premier.
          </div>
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/50 text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-2.5">Référence</th>
                <th scope="col" className="px-4 py-2.5">Date EAT</th>
                <th scope="col" className="px-4 py-2.5">Fenêtre</th>
                <th scope="col" className="px-4 py-2.5">Canaux diffusés</th>
                <th scope="col" className="px-4 py-2.5">Créé</th>
                <th scope="col" className="px-4 py-2.5 text-right">Consulter</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {archives.map((a) => (
                <tr key={a.id}>
                  <td className="px-4 py-2 font-bold text-sky-300">{a.ref_code}</td>
                  <td className="px-4 py-2 text-slate-200">{a.sitrep_date_eat}</td>
                  <td className="px-4 py-2 text-slate-300">{a.period_hours}h</td>
                  <td className="px-4 py-2 text-slate-300">{a.sent_channels_count}</td>
                  <td className="px-4 py-2 text-slate-400">{formatRelativeTime(a.created_at)}</td>
                  <td className="px-4 py-2 text-right space-x-2">
                    <a
                      href={`/api/sitrep/morning/${a.id}/html`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-sky-400 hover:underline font-semibold"
                    >
                      A4 HTML
                    </a>
                    <a
                      href={`/api/sitrep/morning/${a.id}/map.png`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-emerald-400 hover:underline font-semibold"
                    >
                      Carte PNG
                    </a>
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

export function MonthlyReportPanel() {
  const defaultMonth = new Date().toISOString().slice(0, 7);
  const [month, setMonth] = useState(defaultMonth);

  const reportQuery = useQuery({
    queryKey: ["monthly-report-preview", month],
    queryFn: () => api.getMonthlyReportPreview(month),
  });

  const d = reportQuery.data;
  const k = d?.kpis;

  return (
    <div className="space-y-5">
      {/* Barre sélection mois & exports */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-slate-100 flex items-center gap-2">
            <Calendar className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            Rapport Mensuel d&apos;Activité SDAT (Compteurs exacts anti-purge)
          </h2>
          <p className="text-[11px] text-slate-400 mt-0.5">
            Fusionne les compteurs historiques purgés (<code className="text-slate-300">daily_activity_metrics</code>) et les dépêches actives : volumes exacts même après purge 48h/10j.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="month"
            aria-label="Mois du rapport"
            value={month}
            onChange={(e) => setMonth(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
          />
          <a
            href={`/api/reports/monthly/export/docx?month=${encodeURIComponent(month)}`}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-sky-500"
          >
            <FileText className="h-3.5 w-3.5" aria-hidden="true" />
            Word (.docx)
          </a>
          <a
            href={`/api/reports/monthly/export/xlsx?month=${encodeURIComponent(month)}`}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-emerald-500"
          >
            <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
            Excel 6 onglets (.xlsx)
          </a>
        </div>
      </section>

      {reportQuery.isLoading || !d || !k ? (
        <div className="p-8 text-center text-xs text-slate-400">Calcul du bilan mensuel {month}...</div>
      ) : (
        <>
          {/* KPIs Mensuels */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
            <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5">
              <div className="text-[11px] text-slate-400">Dépêches collectées ({d.month})</div>
              <div className="text-2xl font-extrabold text-white mt-0.5">{k.total}</div>
              <div className="text-[10px] text-slate-400 mt-0.5">
                {d.prev_month} : {k.prev_month_total}{" "}
                {k.delta_pct !== null ? `(${k.delta_pct > 0 ? "+" : ""}${k.delta_pct}%)` : ""}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5">
              <div className="text-[11px] text-slate-400">Prioritaires / Cotées OTAN</div>
              <div className="text-2xl font-extrabold text-rose-400 mt-0.5">{k.priority}</div>
              <div className="text-[10px] text-slate-400 mt-0.5">{k.nato_graded} cotée(s) • {k.translated} traduite(s) FR</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5">
              <div className="text-[11px] text-slate-400">Revues SDAT &amp; SITREP</div>
              <div className="text-2xl font-extrabold text-sky-300 mt-0.5">
                {k.bulletins_count} / {k.sitreps_count}
              </div>
              <div className="text-[10px] text-slate-400 mt-0.5">{k.validated} validée(s) Chef • {k.rejected} écartée(s)</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5">
              <div className="text-[11px] text-slate-400">Dossiers d&apos;enquête &amp; Alertes</div>
              <div className="text-2xl font-extrabold text-emerald-300 mt-0.5">{k.cases_active_count}</div>
              <div className="text-[10px] text-slate-400 mt-0.5">
                {k.notifications_sent} notification(s) • {k.source_auto_healed_events} Auto-Heal
              </div>
            </div>
          </div>

          {/* Tableaux synthèse Théâtres, Sources & Cibles */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 text-xs">
            <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-2">
              <h3 className="font-bold text-slate-200 uppercase tracking-wider text-[11px]">Top Théâtres / Thèmes</h3>
              {d.theaters.length === 0 ? (
                <p className="text-slate-400">Aucune donnée sur {d.month}.</p>
              ) : (
                <ul className="space-y-1.5">
                  {d.theaters.slice(0, 10).map((t) => (
                    <li key={t.name} className="flex items-center justify-between text-slate-300">
                      <span className="truncate">{t.name}</span>
                      <span className="font-bold text-sky-300">{t.total}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-2">
              <h3 className="font-bold text-slate-200 uppercase tracking-wider text-[11px]">Top Sources &amp; Grade OTAN</h3>
              {d.sources.length === 0 ? (
                <p className="text-slate-400">Aucune donnée sur {d.month}.</p>
              ) : (
                <ul className="space-y-1.5">
                  {d.sources.slice(0, 10).map((s) => (
                    <li key={s.name} className="flex items-center justify-between gap-2 text-slate-300">
                      <span className="truncate">{s.name}</span>
                      <span className="whitespace-nowrap">
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-amber-300 mr-1.5">
                          {s.reliability_grade}
                        </span>
                        <strong className="text-sky-300">{s.total}</strong>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-2">
              <h3 className="font-bold text-slate-200 uppercase tracking-wider text-[11px]">Top Cibles Canoniques</h3>
              {d.entities.length === 0 ? (
                <p className="text-slate-400">Aucune cible détectée sur {d.month}.</p>
              ) : (
                <ul className="space-y-1.5">
                  {d.entities.slice(0, 10).map((e) => (
                    <li key={e.name} className="flex items-center justify-between text-slate-300">
                      <span className="truncate">{e.name}</span>
                      <span className="font-bold text-emerald-300">{e.total}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}

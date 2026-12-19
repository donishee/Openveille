import { useState } from "react";
import { Flame, Link2, RefreshCw, Sun } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { SolarChronoResponse } from "../../types/api";

const REGIONAL_PRESETS = [
  { label: "Djibouti-Ville", lat: 11.5886, lon: 43.1456 },
  { label: "Sanaa (Yémen)", lat: 15.3694, lon: 44.191 },
  { label: "Mogadiscio", lat: 2.0469, lon: 45.3182 },
  { label: "Addis-Abeba", lat: 9.032, lon: 38.7469 },
  { label: "Asmara", lat: 15.3229, lon: 38.9251 },
  { label: "Hargeisa", lat: 9.56, lon: 44.065 },
];

export function ThreatFeedsSubPanel() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();
  const [regionalOnly, setRegionalOnly] = useState(false);

  const feedsQuery = useQuery({
    queryKey: ["cyber-threat-feeds", regionalOnly],
    queryFn: () => api.getThreatFeeds({ regional_only: regionalOnly || undefined, limit: 60 }),
  });

  const syncMut = useMutation({
    mutationFn: () => api.syncThreatFeeds(),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["cyber-threat-feeds"] });
      qc.invalidateQueries({ queryKey: ["cyber-surface-alerts"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast(
        `Feeds synchronisés : +${res.ransomware_inserted} Ransomware.live (${res.regional_hits} régionaux), +${res.urlhaus_inserted} URLhaus.`,
        res.errors.length ? "warning" : "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  return (
    <div className="rounded-xl border border-orange-500/35 bg-slate-900/75 p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-orange-300 flex items-center gap-1.5">
            <Flame className="h-4 w-4" aria-hidden="true" />
            Flux Menaces Temps Réel — Ransomware.live, OpenPhish &amp; Feodo C2 ({feedsQuery.data?.total ?? 0})
          </h3>
          <p className="text-[11px] text-slate-400">
            Revendications ransomware, phishing actif et serveurs C2 botnets (100 % gratuit, sans clé API).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            aria-pressed={regionalOnly}
            onClick={() => setRegionalOnly((v) => !v)}
            className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${
              regionalOnly ? "border-rose-500/60 bg-rose-500/20 text-rose-200" : "border-slate-700 bg-slate-950 text-slate-300"
            }`}
          >
            Corne / Afrique / Mer Rouge ({feedsQuery.data?.regional_total ?? 0})
          </button>
          <button
            type="button"
            disabled={syncMut.isPending}
            onClick={() => syncMut.mutate()}
            className="inline-flex items-center gap-1 rounded-lg bg-orange-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-orange-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
            Sync Ransomware + Phishing + C2
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-2 max-h-72 overflow-y-auto pr-1">
        {(feedsQuery.data?.items || []).length === 0 ? (
          <p className="text-xs text-slate-400 col-span-2 py-4 text-center">
            Cliquez sur <strong>Sync Ransomware + URLhaus</strong> pour charger les dernières victimes ransomware et URLs malveillantes.
          </p>
        ) : (
          (feedsQuery.data?.items || []).map((f) => (
            <div
              key={f.id}
              className={`rounded-lg border p-2.5 text-[11px] space-y-1 ${
                f.is_regional ? "border-rose-500/50 bg-rose-950/25" : "border-slate-800 bg-slate-950/75"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-bold text-white truncate">{f.title}</span>
                <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[9.5px] uppercase text-orange-300 shrink-0">
                  {f.feed_source === "ransomware_live" ? f.country || "Ransomware" : f.feed_source === "feodo_c2" ? "Feodo C2" : "OpenPhish"}
                </span>
              </div>
              <code className="block font-mono text-[10px] text-cyan-300 truncate">{f.indicator_defanged}</code>
              <div className="text-[10px] text-slate-400 line-clamp-1">{f.detail}</div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

export function CorrelationSubPanel() {
  const corrQuery = useQuery({
    queryKey: ["cyber-correlation"],
    queryFn: () => api.getCyberCorrelation(30),
  });
  const data = corrQuery.data;

  return (
    <div className="rounded-xl border border-violet-500/35 bg-violet-950/10 p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-extrabold uppercase tracking-wider text-violet-300 flex items-center gap-1.5">
          <Link2 className="h-4 w-4" aria-hidden="true" />
          Corrélation Multi-Affaires &amp; IOC Récurrents
        </h3>
        <span className="text-[10px] text-slate-400">
          {data?.stats.cross_case_iocs_count ?? 0} IOC inter-dossiers · {data?.stats.cross_case_entities_count ?? 0} cible(s) partagée(s) · {data?.stats.multi_source_iocs_count ?? 0} IOC multi-sources
        </span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-[11px]">
        <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-1.5">
          <div className="font-bold text-rose-300">IOC partagés entre ≥2 Dossiers</div>
          {(data?.cross_case_iocs || []).length === 0 ? (
            <div className="text-slate-500">Aucun croisement inter-dossiers détecté.</div>
          ) : (
            data!.cross_case_iocs.map((x, i) => (
              <div key={i} className="border-t border-slate-800/70 pt-1">
                <code className="font-mono text-cyan-200">{x.value_defanged}</code>
                <div className="text-[10px] text-slate-400">{x.cases_count} dossiers : {x.cases_list}</div>
              </div>
            ))
          )}
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-1.5">
          <div className="font-bold text-amber-300">Cibles communes entre ≥2 Dossiers</div>
          {(data?.cross_case_entities || []).length === 0 ? (
            <div className="text-slate-500">Aucune cible commune entre dossiers.</div>
          ) : (
            data!.cross_case_entities.slice(0, 8).map((x, i) => (
              <div key={i} className="border-t border-slate-800/70 pt-1">
                <div className="font-semibold text-white">{x.entity_name} ({x.cases_count})</div>
                <div className="text-[10px] text-slate-400 truncate">{x.cases.join(" · ")}</div>
              </div>
            ))
          )}
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-1.5">
          <div className="font-bold text-cyan-300">IOC récurrents multi-sources</div>
          {(data?.multi_source_iocs || []).length === 0 ? (
            <div className="text-slate-500">Aucun IOC récurrent multi-sources.</div>
          ) : (
            data!.multi_source_iocs.slice(0, 8).map((x, i) => (
              <div key={i} className="border-t border-slate-800/70 pt-1">
                <code className="font-mono text-cyan-200 break-all">{x.value_defanged}</code>
                <div className="text-[10px] text-slate-400">
                  {x.articles_count} dépêches · {x.sources_count} source(s)
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}

export function SolarChronoPanel() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const [lat, setLat] = useState("11.5886");
  const [lon, setLon] = useState("43.1456");
  const [dtIso, setDtIso] = useState(() => new Date().toISOString().slice(0, 16) + "+03:00");
  const [res, setRes] = useState<SolarChronoResponse | null>(null);

  const calcMut = useMutation({
    mutationFn: () =>
      api.computeSolarChrono({
        lat: Number(lat),
        lon: Number(lon),
        datetime_iso: dtIso.trim(),
      }),
    onSuccess: (data) => setRes(data),
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  return (
    <div className="rounded-xl border border-amber-500/35 bg-slate-900/75 p-4 space-y-3">
      <h3 className="text-xs font-extrabold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
        <Sun className="h-4 w-4" aria-hidden="true" />
        Chronolocalisation Solaire (Vérification Ombres — 100 % Offline)
      </h3>
      <div className="flex flex-wrap gap-1.5">
        {REGIONAL_PRESETS.map((p) => (
          <button
            key={p.label}
            type="button"
            onClick={() => {
              setLat(String(p.lat));
              setLon(String(p.lon));
            }}
            className="rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10px] text-slate-300 hover:border-amber-400 hover:text-amber-200"
          >
            {p.label}
          </button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-2 text-xs">
        <input
          type="text"
          value={lat}
          onChange={(e) => setLat(e.target.value)}
          placeholder="Latitude"
          className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white"
        />
        <input
          type="text"
          value={lon}
          onChange={(e) => setLon(e.target.value)}
          placeholder="Longitude"
          className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white"
        />
      </div>
      <div className="flex gap-2">
        <input
          type="text"
          value={dtIso}
          onChange={(e) => setDtIso(e.target.value)}
          placeholder="2026-12-20T09:30:00+03:00"
          className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-mono text-white"
        />
        <button
          type="button"
          onClick={() => calcMut.mutate()}
          disabled={calcMut.isPending}
          className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
        >
          Calculer
        </button>
      </div>

      {res && (
        <div className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-[11px] space-y-1.5">
          <div className="font-semibold text-amber-200">{res.verdict}</div>
          <div className="flex flex-wrap gap-3 text-[10px] text-slate-400">
            <span>Élévation : <strong className="text-white">{res.solar_elevation_deg}°</strong></span>
            <span>Soleil : <strong className="text-amber-300">{res.sun_compass} ({res.solar_azimuth_deg}°)</strong></span>
            <span>Ombre : <strong className="text-cyan-300">{res.shadow_compass} ({res.shadow_azimuth_deg}°)</strong></span>
            {res.shadow_length_ratio !== null && (
              <span>Ratio ombre : <strong className="text-white">{res.shadow_length_ratio}×</strong></span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

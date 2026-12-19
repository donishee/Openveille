import { useState } from "react";
import {
  AlertTriangle,
  Compass,
  ExternalLink,
  Loader2,
  RefreshCw,
  Scale,
  Search,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { EnrichmentResponse, OsintPivotResponse } from "../../types/api";
import { formatRelativeTime, getCleanArticleUrl } from "../../utils/safe";

export function OsintPivotPanel() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);

  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("auto");
  const [pivotRes, setPivotRes] = useState<OsintPivotResponse | null>(null);
  const [enrichRes, setEnrichRes] = useState<EnrichmentResponse | null>(null);

  const pivotMut = useMutation({
    mutationFn: async () => {
      const p = await api.runOsintPivot({ query: query.trim(), kind, check_wayback: true });
      setPivotRes(p);
      setEnrichRes(null);
      if (["domain", "ipv4", "sha256", "sha1", "md5", "crypto_btc", "crypto_eth", "crypto_tron", "cve"].includes(p.detected_kind)) {
        try {
          const enr = await api.enrichIndicator({ ioc_type: p.detected_kind, value: query.trim() });
          setEnrichRes(enr);
        } catch {
          // Non bloquant
        }
      }
      return p;
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const riskBadge = (level: string) => {
    if (level === "critical") return "bg-rose-600/30 text-rose-200 border-rose-500/50";
    if (level === "high") return "bg-amber-600/30 text-amber-200 border-amber-500/50";
    if (level === "medium") return "bg-yellow-500/20 text-yellow-200 border-yellow-500/40";
    return "bg-emerald-500/20 text-emerald-200 border-emerald-500/40";
  };

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-cyan-500/30 bg-slate-900/80 p-4 space-y-3">
        <div>
          <h2 className="text-sm font-extrabold text-white flex items-center gap-2">
            <Compass className="h-4 w-4 text-cyan-400" aria-hidden="true" />
            Atelier Pivot OSINT, Enrichissement Technique &amp; Google Dorks SDAT
          </h2>
          <p className="text-[11px] text-slate-400 mt-0.5">
            Saisissez un <strong>nom, domaine, IPv4, email, @pseudo, téléphone (+253…), hash SHA-256, CVE ou portefeuille crypto</strong> : croisement immédiat base locale + Sanctions ONU + RDAP/DNS/Abuse.ch + Wayback Machine + Google Dorks prêts à cliquer.
          </p>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (query.trim().length >= 2) pivotMut.mutate();
          }}
          className="flex flex-wrap gap-2"
        >
          <input
            type="text"
            required
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Ex : djiboutitelecom.dj, 185.220.101.4, Al-Shabaab, @handle, CVE-2025-..."
            className="flex-1 min-w-[260px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
          />
          <select
            aria-label="Type d'identifiant"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-200"
          >
            <option value="auto">Détection auto</option>
            <option value="person">Personne / Organisation</option>
            <option value="domain">Domaine</option>
            <option value="ipv4">Adresse IPv4</option>
            <option value="email">Email</option>
            <option value="phone">Téléphone</option>
            <option value="username">Pseudonyme (@)</option>
          </select>
          <button
            type="submit"
            disabled={pivotMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-bold text-white hover:bg-cyan-500 disabled:opacity-50"
          >
            {pivotMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" /> : <Search className="h-3.5 w-3.5" aria-hidden="true" />}
            <span>Lancer Pivot OSINT</span>
          </button>
        </form>
      </div>

      {/* Fiche Enrichissement Technique 1-Clic */}
      {enrichRes && (
        <div className="rounded-xl border border-violet-500/40 bg-violet-950/15 p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-violet-300" aria-hidden="true" />
              <span className="text-xs font-extrabold uppercase text-violet-200">
                Fiche Enrichissement Technique ({enrichRes.ioc_type.toUpperCase()})
              </span>
              <code className="font-mono text-xs text-cyan-200">{enrichRes.value_defanged}</code>
            </div>
            <span className={`rounded border px-2.5 py-0.5 text-xs font-extrabold ${riskBadge(enrichRes.risk_level)}`}>
              Score risque : {enrichRes.risk_score}/100 ({enrichRes.risk_level.toUpperCase()})
            </span>
          </div>
          <p className="text-xs text-slate-200">{enrichRes.summary}</p>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-[11px]">
            {enrichRes.data.dns && (
              <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1">
                <div className="font-bold text-cyan-300">DNS Passif</div>
                <div>A : {(enrichRes.data.dns.A || []).join(", ") || "—"}</div>
                <div>MX : {(enrichRes.data.dns.MX || []).slice(0, 2).join(", ") || "—"}</div>
                <div>NS : {(enrichRes.data.dns.NS || []).slice(0, 2).join(", ") || "—"}</div>
              </div>
            )}
            {enrichRes.data.rdap && (
              <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1">
                <div className="font-bold text-cyan-300">RDAP / WHOIS</div>
                {Object.entries(enrichRes.data.rdap).slice(0, 5).map(([k, v]) => (
                  <div key={k} className="truncate">
                    <span className="text-slate-400">{k} :</span>{" "}
                    <span className="text-slate-200">{Array.isArray(v) ? v.join(", ") : String(v ?? "—")}</span>
                  </div>
                ))}
              </div>
            )}
            {enrichRes.data.blockchain && (
              <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1">
                <div className="font-bold text-emerald-300">Blockchain BTC</div>
                <div>Transactions : {enrichRes.data.blockchain.tx_count}</div>
                <div>Total reçu : {enrichRes.data.blockchain.total_received_btc} BTC</div>
                <div>Solde : {enrichRes.data.blockchain.balance_btc} BTC</div>
              </div>
            )}
          </div>
        </div>
      )}

      {pivotRes && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {/* Colonne gauche : Résultats internes + Sanctions ONU */}
          <div className="space-y-3">
            {pivotRes.local_hits.sanctions.length > 0 && (
              <div className="rounded-xl border border-rose-500/60 bg-rose-950/35 p-3.5 space-y-2">
                <div className="text-xs font-extrabold text-rose-200 flex items-center gap-1.5">
                  <AlertTriangle className="h-4 w-4 text-rose-400" aria-hidden="true" />
                  CORRESPONDANCE SANCTIONS ONU ({pivotRes.local_hits.sanctions.length})
                </div>
                {pivotRes.local_hits.sanctions.map((s) => (
                  <div key={s.id} className="rounded-lg bg-slate-950/80 border border-rose-500/30 p-2 text-[11px]">
                    <div className="font-bold text-white">
                      [{s.external_id}] {s.name}
                    </div>
                    <div className="text-rose-200">{s.program} · Inscrit : {s.listed_on || "N/A"}</div>
                    {s.remarks && <div className="text-slate-400 mt-0.5 line-clamp-2">{s.remarks}</div>}
                  </div>
                ))}
              </div>
            )}

            <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5 space-y-2">
              <div className="text-xs font-extrabold uppercase text-sky-300">
                Base interne OpenVeille ({pivotRes.local_hits.articles.length} dépêche(s) · {pivotRes.local_hits.cases.length} dossier(s) · {pivotRes.local_hits.iocs.length} IOC)
              </div>
              {pivotRes.local_hits.articles.length === 0 ? (
                <p className="text-[11px] text-slate-400">Aucune dépêche interne correspondante.</p>
              ) : (
                <ul className="space-y-1.5">
                  {pivotRes.local_hits.articles.map((a) => (
                    <li key={a.id} className="text-xs">
                      <button
                        type="button"
                        onClick={() => {
                          setActiveSection("desk");
                          selectArticle(a.id);
                        }}
                        className="text-left text-slate-200 hover:text-cyan-300 hover:underline"
                      >
                        <strong className="text-sky-400">[{a.source_name}]</strong> {a.title}{" "}
                        <span className="text-[10px] text-slate-500">({formatRelativeTime(a.published_at)})</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {pivotRes.wayback && (
              <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5 text-xs flex items-center justify-between gap-2">
                <div>
                  <div className="font-bold text-slate-200">Wayback Machine (Archives Web)</div>
                  <div className="text-[11px] text-slate-400">
                    {pivotRes.wayback.available
                      ? `Capture archivée disponible (${pivotRes.wayback.timestamp})`
                      : "Consulter l'historique complet sur web.archive.org"}
                  </div>
                </div>
                <a
                  href={getCleanArticleUrl(pivotRes.wayback.url)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1.5 text-[11px] font-semibold text-cyan-200 hover:bg-slate-700"
                >
                  Ouvrir <ExternalLink className="h-3 w-3" aria-hidden="true" />
                </a>
              </div>
            )}
          </div>

          {/* Colonne droite : Google Dorks SDAT & Pivots externes */}
          <div className="space-y-3">
            <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5 space-y-2">
              <div className="text-xs font-extrabold uppercase text-amber-300">
                Google Dorks SDAT ({pivotRes.detected_kind})
              </div>
              <div className="space-y-2">
                {pivotRes.dorks.map((d, i) => (
                  <div key={i} className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-slate-200">{d.label}</span>
                      <a
                        href={getCleanArticleUrl(d.url)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded bg-sky-600/25 border border-sky-500/40 px-2 py-0.5 text-[10px] font-semibold text-sky-200 hover:bg-sky-600/40 shrink-0"
                      >
                        Lancer <ExternalLink className="h-2.5 w-2.5" aria-hidden="true" />
                      </a>
                    </div>
                    <code className="block font-mono text-[10px] text-amber-200/90 break-all">{d.query}</code>
                  </div>
                ))}
              </div>
            </div>

            {pivotRes.pivots.length > 0 && (
              <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5 space-y-2">
                <div className="text-xs font-extrabold uppercase text-cyan-300">Liens Pivots Passifs</div>
                <div className="flex flex-wrap gap-2">
                  {pivotRes.pivots.map((pv, idx) => (
                    <a
                      key={idx}
                      href={getCleanArticleUrl(pv.url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-[11px] font-semibold text-slate-200 hover:border-cyan-500 hover:text-cyan-200"
                    >
                      <span>{pv.label}</span>
                      <ExternalLink className="h-3 w-3" aria-hidden="true" />
                    </a>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export function SanctionsOfflinePanel() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const qc = useQueryClient();

  const [q, setQ] = useState("");
  const [program, setProgram] = useState("all");

  const sanctionsQuery = useQuery({
    queryKey: ["sanctions-search", q, program],
    queryFn: () => api.searchSanctions({ q: q.trim() || undefined, program: program === "all" ? undefined : program, limit: 80 }),
  });

  const screenQuery = useQuery({
    queryKey: ["sanctions-screen-entities"],
    queryFn: () => api.screenSdatEntitiesSanctions(),
  });

  const syncMut = useMutation({
    mutationFn: () => api.syncSanctions(),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["sanctions-search"] });
      qc.invalidateQueries({ queryKey: ["sanctions-screen-entities"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast(`Liste consolidée ONU synchronisée : ${res.total_in_db} entrée(s) stockées en local offline.`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
      <div className="lg:col-span-2 space-y-3">
        <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" aria-hidden="true" />
              <input
                type="search"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Cribler un nom, alias, référence ONU (offline)..."
                className="rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder:text-slate-500 w-64"
              />
            </div>
            <select
              aria-label="Filtrer programme ONU"
              value={program}
              onChange={(e) => setProgram(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
            >
              <option value="all">Tous programmes ({sanctionsQuery.data?.total_in_db ?? 0})</option>
              {(sanctionsQuery.data?.programs || []).map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            disabled={syncMut.isPending}
            onClick={() => syncMut.mutate()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
            <span>{syncMut.isPending ? "Téléchargement XML ONU..." : "Sync Liste Consolidée ONU"}</span>
          </button>
        </div>

        <div className="space-y-2">
          {(sanctionsQuery.data?.items || []).map((s) => (
            <div key={s.id} className="rounded-xl border border-slate-800 bg-slate-900/75 p-3 space-y-1">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                <div className="flex items-center gap-2">
                  <span className="rounded bg-rose-600/25 border border-rose-500/40 px-2 py-0.5 font-mono font-bold text-rose-200">
                    {s.external_id}
                  </span>
                  <span className="font-bold text-white">{s.name}</span>
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-slate-300">
                    {s.entity_type}
                  </span>
                </div>
                <span className="text-amber-300 font-semibold">{s.program}</span>
              </div>
              {s.aliases.length > 0 && (
                <div className="text-[11px] text-slate-400">Alias : {s.aliases.slice(0, 8).join(" · ")}</div>
              )}
              {s.remarks && <p className="text-[11px] text-slate-300 line-clamp-2">{s.remarks}</p>}
            </div>
          ))}
        </div>
      </div>

      {/* Criblage automatique des Cibles SDAT */}
      <aside className="rounded-xl border border-rose-500/35 bg-rose-950/15 p-4 space-y-3 h-fit">
        <h2 className="text-xs font-extrabold uppercase tracking-wider text-rose-300 flex items-center gap-1.5">
          <Scale className="h-4 w-4" aria-hidden="true" />
          Cibles SDAT sous Sanctions ONU ({screenQuery.data?.count ?? 0})
        </h2>
        <p className="text-[11px] text-slate-400">
          Croisement 100 % hors-ligne entre votre référentiel de Cibles SDAT et la liste consolidée du Conseil de Sécurité de l&apos;ONU.
        </p>
        <div className="space-y-2">
          {(screenQuery.data?.matches || []).map((m, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => openEntityDossier(m.sdat_entity)}
              className="w-full text-left rounded-lg border border-rose-500/35 bg-slate-950/85 p-2.5 hover:border-rose-400 transition-colors"
            >
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="font-bold text-white flex items-center gap-1">
                  <ShieldAlert className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
                  {m.sdat_entity}
                </span>
                <span className="font-mono text-[10px] text-rose-300">{m.sanction_id}</span>
              </div>
              <div className="text-[10px] text-amber-200 mt-0.5">{m.program}</div>
              <div className="text-[10px] text-slate-400 line-clamp-2 mt-0.5">{m.remarks}</div>
            </button>
          ))}
        </div>
      </aside>
    </div>
  );
}

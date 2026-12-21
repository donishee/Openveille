import { AlertTriangle, Lock, Radio, ShieldCheck, UserCheck } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";

/**
 * Barre de statut opérationnelle gouvernementale (pied de poste C4ISR, desktop uniquement).
 * Affiche en permanence la posture souveraine, l'intégrité SHA-256, la santé collecte et les raccourcis clés.
 */
export function StatusFooter() {
  const analystName = useDeskStore((s) => s.analystName);
  const analystRole = useDeskStore((s) => s.analystRole);
  const sovereignStrictMode = useDeskStore((s) => s.sovereignStrictMode);
  const mediaProxyEnabled = useDeskStore((s) => s.mediaProxyEnabled);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const setActiveCyberTab = useDeskStore((s) => s.setActiveCyberTab);
  const setShowCommandPalette = useDeskStore((s) => s.setShowCommandPalette);

  const { data: stats } = useQuery({
    queryKey: ["stats"],
    queryFn: ({ signal }) => api.getStats(signal),
    staleTime: 60_000,
  });

  const { data: cyberSummary } = useQuery({
    queryKey: ["cyber-summary"],
    queryFn: () => api.getCyberSummary(),
    staleTime: 60_000,
  });

  const auditValid = cyberSummary?.audit_chain_valid !== false;
  const failingSources = stats?.sources_failing_count ?? 0;

  return (
    <footer
      aria-label="Barre de statut opérationnelle"
      className="hidden md:flex shrink-0 h-7 items-center justify-between gap-3 border-t border-slate-800/90 bg-[#050914] px-3.5 text-[10.5px] text-slate-400 select-none"
    >
      <div className="flex items-center gap-3 min-w-0">
        <span className="inline-flex items-center gap-1.5 font-bold tracking-wider text-slate-300 uppercase">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
          OPENVEILLE V9.5
        </span>

        <span className="text-slate-700" aria-hidden="true">|</span>

        <button
          type="button"
          onClick={() => {
            setActiveSection("cyber");
            setActiveCyberTab("opsec");
          }}
          className={`inline-flex items-center gap-1 font-medium transition-colors ${
            auditValid ? "text-emerald-300/90 hover:text-emerald-200" : "text-rose-300 hover:text-rose-200 font-bold"
          }`}
          title="Vérifier la chaîne cryptographique d'audit SHA-256"
        >
          <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden="true" />
          <span>{auditValid ? "Audit SHA-256 : Intègre" : "Audit SHA-256 : Alerte"}</span>
        </button>

        <span className="text-slate-700" aria-hidden="true">|</span>

        <button
          type="button"
          onClick={() => {
            setActiveSection("cyber");
            setActiveCyberTab("opsec");
          }}
          className={`inline-flex items-center gap-1 transition-colors ${
            sovereignStrictMode ? "text-amber-300 font-semibold" : "text-slate-400 hover:text-slate-200"
          }`}
        >
          <Lock className="h-3 w-3 shrink-0" aria-hidden="true" />
          <span>
            {sovereignStrictMode
              ? "Posture : Souverain Strict"
              : mediaProxyEnabled
                ? "Proxy OPSEC : Actif"
                : "Proxy OPSEC : Standard"}
          </span>
        </button>

        <span className="text-slate-700 hidden lg:inline" aria-hidden="true">|</span>

        <button
          type="button"
          onClick={() => setActiveSection("sources")}
          className={`hidden lg:inline-flex items-center gap-1 ov-tabular transition-colors ${
            failingSources > 0 ? "text-amber-300 hover:text-amber-200" : "text-slate-400 hover:text-slate-200"
          }`}
        >
          {failingSources > 0 ? (
            <AlertTriangle className="h-3 w-3 shrink-0 text-amber-400" aria-hidden="true" />
          ) : (
            <Radio className="h-3 w-3 shrink-0 text-sky-400" aria-hidden="true" />
          )}
          <span>
            {stats?.sources_active ?? 0} source(s) active(s)
            {failingSources > 0 ? ` · ${failingSources} dégradée(s)` : ""}
          </span>
        </button>
      </div>

      <div className="flex items-center gap-3 shrink-0">
        <span className="hidden xl:inline-flex items-center gap-1 text-slate-400">
          <UserCheck className="h-3 w-3 text-sky-400" aria-hidden="true" />
          <span className="font-medium text-slate-300">{analystName}</span>
          <span className="text-slate-500">({analystRole === "chief" ? "Chef de Service" : "Analyste"})</span>
        </span>

        <button
          type="button"
          onClick={() => setShowCommandPalette(true)}
          className="inline-flex items-center gap-1.5 text-slate-400 hover:text-sky-300 transition-colors"
        >
          <kbd className="rounded border border-slate-700 bg-slate-900 px-1 py-0.2 font-mono text-[9.5px] text-slate-300">
            Ctrl+K
          </kbd>
          <span>Commandes</span>
          <span className="text-slate-600 hidden lg:inline">·</span>
          <span className="hidden lg:inline text-slate-500">/ Recherche · ? Aide</span>
        </button>
      </div>
    </footer>
  );
}

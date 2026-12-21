import { AlertTriangle, Lock, Radio, ShieldCheck } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";

/**
 * Barre de statut discrète (24px, style Palantir Blueprint / VS Code / OpenCTI).
 * Regroupe les mentions institutionnelles et l'état système sans encombrer le haut de l'écran.
 */
export function StatusFooter() {
  const sovereignStrictMode = useDeskStore((s) => s.sovereignStrictMode);
  const mediaProxyEnabled = useDeskStore((s) => s.mediaProxyEnabled);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const setActiveCyberTab = useDeskStore((s) => s.setActiveCyberTab);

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
      aria-label="Barre de statut système"
      className="hidden md:flex shrink-0 h-6 items-center justify-between gap-3 border-t border-[#252a31] bg-[#111418] px-3 text-[11px] text-[#738091] select-none"
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <span className="font-medium text-[#8f99a8] truncate">
          République de Djibouti · Police Nationale · SDAT
        </span>
        <span className="text-[#2f343c]" aria-hidden="true">|</span>
        <span className="text-[#8f99a8]">Diffusion restreinte</span>
      </div>

      <div className="flex items-center gap-3 shrink-0 ov-tabular">
        <button
          type="button"
          onClick={() => setActiveSection("sources")}
          className={`inline-flex items-center gap-1 transition-colors ${
            failingSources > 0 ? "text-[#ec9a3c]" : "text-[#8f99a8] hover:text-[#dce0e5]"
          }`}
        >
          {failingSources > 0 ? (
            <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden="true" />
          ) : (
            <Radio className="h-3 w-3 shrink-0 text-[#738091]" aria-hidden="true" />
          )}
          <span>
            {stats?.sources_active ?? 0} sources{failingSources > 0 ? ` (${failingSources} en erreur)` : ""}
          </span>
        </button>

        <button
          type="button"
          onClick={() => {
            setActiveSection("cyber");
            setActiveCyberTab("opsec");
          }}
          className={`inline-flex items-center gap-1 transition-colors ${
            auditValid ? "text-[#8f99a8] hover:text-[#dce0e5]" : "text-[#e76a6e] font-medium"
          }`}
        >
          <ShieldCheck className={`h-3 w-3 shrink-0 ${auditValid ? "text-[#32a467]" : "text-[#e76a6e]"}`} aria-hidden="true" />
          <span>{auditValid ? "Audit SHA-256 intègre" : "Rupture audit SHA-256"}</span>
        </button>

        <button
          type="button"
          onClick={() => {
            setActiveSection("cyber");
            setActiveCyberTab("opsec");
          }}
          className="inline-flex items-center gap-1 text-[#8f99a8] hover:text-[#dce0e5] transition-colors"
        >
          <Lock className="h-3 w-3 shrink-0 text-[#738091]" aria-hidden="true" />
          <span>
            {sovereignStrictMode ? "Souverain strict" : mediaProxyEnabled ? "Proxy OPSEC" : "Direct"}
          </span>
        </button>
      </div>
    </footer>
  );
}

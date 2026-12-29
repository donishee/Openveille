import { useState } from "react";
import {
  Bell,
  BookOpen,
  Bot,
  Briefcase,
  Cpu,
  Globe2,
  HelpCircle,
  Newspaper,
  PanelLeftClose,
  PanelLeftOpen,
  Radar,
  Rss,
  Shield,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  Users,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { type AppSection, useDeskStore } from "../../stores/useDeskStore";
import { ProfileModal } from "../ui/ProfileModal";

type RailGroup = {
  label: string;
  items: Array<{ id: AppSection; label: string; icon: typeof Newspaper }>;
};

const RAIL_GROUPS: RailGroup[] = [
  {
    label: "Veille",
    items: [
      { id: "desk", label: "Desk", icon: Newspaper },
      { id: "jarvis", label: "Jarvis", icon: Bot },
      { id: "map", label: "Carte tactique", icon: Globe2 },
      { id: "sitrep", label: "SITREP", icon: Radar },
      { id: "entities", label: "Cibles", icon: Users },
    ],
  },
  {
    label: "Enquête",
    items: [
      { id: "cyber", label: "Cyber & SOCMINT", icon: ShieldAlert },
      { id: "cases", label: "Dossiers", icon: Briefcase },
      { id: "bulletin", label: "Revue SDAT", icon: BookOpen },
    ],
  },
  {
    label: "Système",
    items: [
      { id: "sources", label: "Sources", icon: Rss },
      { id: "rules", label: "Alertes", icon: Bell },
      { id: "ai", label: "Moteur IA", icon: Cpu },
    ],
  },
];

/**
 * Rail de navigation vertical principal (architecture OpenCTI / Palantir Blueprint / Linear).
 * Remplace l'empilement horizontal de 10 onglets et libère l'espace vertical pour les données.
 */
export function AppRail() {
  const activeSection = useDeskStore((s) => s.activeSection);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const railCollapsed = useDeskStore((s) => s.railCollapsed);
  const toggleRailCollapsed = useDeskStore((s) => s.toggleRailCollapsed);
  const setShowShortcutsModal = useDeskStore((s) => s.setShowShortcutsModal);
  const analystName = useDeskStore((s) => s.analystName);
  const analystRole = useDeskStore((s) => s.analystRole);
  const [profileOpen, setProfileOpen] = useState(false);

  const { data: stats } = useQuery({
    queryKey: ["stats"],
    queryFn: ({ signal }) => api.getStats(signal),
    refetchInterval: 60_000,
  });
  const { data: aiStatus } = useQuery({
    queryKey: ["ai-status"],
    queryFn: () => api.getAiStatus(),
    staleTime: 60_000,
  });
  const { data: cyberSummary } = useQuery({
    queryKey: ["cyber-summary"],
    queryFn: () => api.getCyberSummary(),
    staleTime: 60_000,
  });
  const { data: jarvisOverview } = useQuery({
    queryKey: ["jarvis-overview-rail"],
    queryFn: async ({ signal }) => {
      try {
        const res = await api.getJarvisOverview({ hours: 24, min_score: 75 }, signal);
        return Array.isArray(res?.concordances) ? res : null;
      } catch {
        return null;
      }
    },
    staleTime: 60_000,
    retry: false,
  });
  const jarvisCriticalCount = Array.isArray(jarvisOverview?.concordances)
    ? jarvisOverview.concordances.filter((c) => c?.status !== "dismissed" && (c?.threat_score ?? 0) >= 75).length
    : 0;

  return (
    <aside
      aria-label="Navigation principale"
      className={`hidden md:flex shrink-0 flex-col border-r border-[#252a31] bg-[#111418] select-none transition-[width] duration-150 ${
        railCollapsed ? "w-[54px]" : "w-[204px]"
      }`}
    >
      {/* En-tête minimaliste institutionnel (zéro halo, zéro dégradé) */}
      <div className="h-[46px] shrink-0 border-b border-[#252a31] px-2.5 flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setActiveSection("desk")}
          title="OpenVeille V9.5 — SDAT"
          className="flex items-center gap-2 min-w-0 text-left rounded-[4px] py-1 px-1 hover:bg-[#1c2127] transition-colors"
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[4px] border border-[#383e47] bg-[#1c2127] text-[#dce0e5]">
            <Shield className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
          {!railCollapsed && (
            <span className="min-w-0 leading-none">
              <span className="block text-[13px] font-semibold tracking-tight text-[#f6f7f9] truncate">
                OpenVeille
              </span>
              <span className="block text-[10px] ov-mono text-[#738091] mt-0.5">
                SDAT · v9.5
              </span>
            </span>
          )}
        </button>

        {!railCollapsed && (
          <button
            type="button"
            onClick={toggleRailCollapsed}
            aria-label="Réduire le menu latéral"
            title="Réduire le rail de navigation"
            className="p-1 rounded-[4px] text-[#738091] hover:bg-[#1c2127] hover:text-[#dce0e5] transition-colors"
          >
            <PanelLeftClose className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        )}
      </div>

      {/* Groupes de navigation */}
      <nav aria-label="Modules OpenVeille" className="flex-1 overflow-y-auto px-2 py-3 space-y-4">
        {RAIL_GROUPS.map((group) => (
          <div key={group.label}>
            {!railCollapsed && (
              <div className="px-2 pb-1 text-[10px] font-medium uppercase tracking-[0.08em] text-[#738091]">
                {group.label}
              </div>
            )}
            <ul className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = activeSection === item.id;
                const badge =
                  item.id === "jarvis" && jarvisCriticalCount > 0
                    ? jarvisCriticalCount
                    : item.id === "bulletin" && stats?.bookmarked_count
                      ? stats.bookmarked_count
                      : item.id === "sources" && stats?.sources_active
                        ? stats.sources_active
                        : item.id === "cyber" &&
                            ((cyberSummary?.advisories_matched ?? 0) + (cyberSummary?.surface_alerts_open ?? 0)) > 0
                          ? (cyberSummary?.advisories_matched ?? 0) + (cyberSummary?.surface_alerts_open ?? 0)
                          : null;
                const hasIssue = item.id === "sources" && (stats?.sources_failing_count ?? 0) > 0;
                const hasJarvisCritical = item.id === "jarvis" && jarvisCriticalCount > 0;
                const hasAiActive = item.id === "ai" && Boolean(aiStatus?.available);

                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      onClick={() => setActiveSection(item.id)}
                      aria-current={active ? "page" : undefined}
                      title={railCollapsed ? item.label : undefined}
                      className={`relative w-full flex items-center ${
                        railCollapsed ? "justify-center px-0" : "justify-between px-2"
                      } h-8 rounded-[4px] text-[13px] transition-colors ${
                        active
                          ? "bg-[#252a31] text-[#f6f7f9] font-medium"
                          : "text-[#abb3bf] hover:bg-[#1c2127] hover:text-[#f6f7f9] font-normal"
                      }`}
                    >
                      {active && (
                        <span
                          className="absolute left-0 top-1.5 bottom-1.5 w-[2px] rounded-r bg-[#4c90f0]"
                          aria-hidden="true"
                        />
                      )}
                      <span className="flex items-center gap-2.5 min-w-0">
                        <Icon
                          className={`h-4 w-4 shrink-0 ${active ? "text-[#f6f7f9]" : "text-[#738091]"}`}
                          aria-hidden="true"
                        />
                        {!railCollapsed && <span className="truncate">{item.label}</span>}
                      </span>

                      {!railCollapsed && (
                        <span className="flex items-center gap-1.5 shrink-0">
                          {hasIssue && (
                            <span
                              className="h-1.5 w-1.5 rounded-full bg-[#cd4246]"
                              title={`${stats?.sources_failing_count} source(s) dégradée(s)`}
                            />
                          )}
                          {hasJarvisCritical && (
                            <span
                              className="h-1.5 w-1.5 rounded-full bg-[#ec9a3c]"
                              title={`${jarvisCriticalCount} concordance(s) critique(s) Jarvis`}
                            />
                          )}
                          {hasAiActive && (
                            <span className="h-1.5 w-1.5 rounded-full bg-[#32a467]" title="IA active" />
                          )}
                          {badge !== null && (
                            <span className="ov-tabular text-[11px] font-medium text-[#8f99a8]">
                              {badge}
                            </span>
                          )}
                        </span>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      {/* Pied de rail : Profil opérateur + Raccourcis + Expansion */}
      <div className="shrink-0 border-t border-[#252a31] p-2 space-y-1">
        <button
          type="button"
          onClick={() => setProfileOpen(true)}
          title={`${analystName} (${analystRole === "chief" ? "Administrateur · Accès complet" : "Analyste"})`}
          className={`w-full flex items-center ${
            railCollapsed ? "justify-center px-0" : "gap-2 px-2"
          } h-9 rounded-[4px] text-xs text-[#abb3bf] hover:bg-[#1c2127] hover:text-[#f6f7f9] transition-colors`}
        >
          {analystRole === "chief" ? (
            <ShieldCheck className="h-4 w-4 text-[#43bf7b] shrink-0" aria-hidden="true" />
          ) : (
            <UserCheck className="h-4 w-4 text-[#8f99a8] shrink-0" aria-hidden="true" />
          )}
          {!railCollapsed && (
            <span className="min-w-0 flex-1 text-left leading-tight">
              <span className="block text-xs font-medium text-[#dce0e5] truncate">{analystName}</span>
              <span className="block text-[10px] text-[#738091] truncate">
                {analystRole === "chief" ? "Admin · accès complet" : "Analyste"}
              </span>
            </span>
          )}
        </button>

        <div className={`flex items-center ${railCollapsed ? "flex-col gap-1" : "justify-between px-1"}`}>
          <button
            type="button"
            onClick={() => setShowShortcutsModal(true)}
            aria-label="Aide des raccourcis clavier"
            title="Raccourcis clavier (?)"
            className="inline-flex h-7 items-center gap-1.5 rounded-[4px] px-1.5 text-[11px] text-[#738091] hover:bg-[#1c2127] hover:text-[#dce0e5] transition-colors"
          >
            <HelpCircle className="h-3.5 w-3.5" aria-hidden="true" />
            {!railCollapsed && <span>Raccourcis</span>}
          </button>

          {railCollapsed && (
            <button
              type="button"
              onClick={toggleRailCollapsed}
              aria-label="Déplier le menu latéral"
              title="Déplier le rail de navigation"
              className="inline-flex h-7 w-7 items-center justify-center rounded-[4px] text-[#738091] hover:bg-[#1c2127] hover:text-[#dce0e5] transition-colors"
            >
              <PanelLeftOpen className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      <ProfileModal open={profileOpen} onClose={() => setProfileOpen(false)} />
    </aside>
  );
}

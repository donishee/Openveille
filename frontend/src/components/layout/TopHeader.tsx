import { useRef, useState } from "react";
import {
  Activity,
  Bell,
  BookOpen,
  Briefcase,
  Cpu,
  Globe2,
  HelpCircle,
  Menu,
  Newspaper,
  Radar,
  RefreshCw,
  Rss,
  Search,
  Shield,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { type AppSection, useDeskStore } from "../../stores/useDeskStore";
import { ProfileModal } from "../ui/ProfileModal";

const PERIODS = [
  { key: "1h", label: "1h" },
  { key: "8h", label: "8h" },
  { key: "24h", label: "24h" },
  { key: "48h", label: "48h" },
  { key: "7d", label: "7j" },
  { key: "all", label: "Tout" },
];

const NAV_TABS: Array<{ id: AppSection; label: string; icon: typeof Newspaper }> = [
  { id: "desk", label: "Desk", icon: Newspaper },
  { id: "map", label: "Carte", icon: Globe2 },
  { id: "cases", label: "Dossiers", icon: Briefcase },
  { id: "cyber", label: "Cyber & OSINT", icon: ShieldAlert },
  { id: "sitrep", label: "SITREP", icon: Radar },
  { id: "entities", label: "Cibles", icon: Users },
  { id: "bulletin", label: "Revue SDAT", icon: BookOpen },
  { id: "sources", label: "Sources", icon: Rss },
  { id: "rules", label: "Alertes", icon: Bell },
  { id: "ai", label: "IA", icon: Cpu },
];

export function TopHeader({ searchInputRef }: { searchInputRef: React.RefObject<HTMLInputElement | null> }) {
  const activeSection = useDeskStore((s) => s.activeSection);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const filters = useDeskStore((s) => s.filters);
  const setFilter = useDeskStore((s) => s.setFilter);
  const toggleSidebar = useDeskStore((s) => s.toggleSidebar);
  const setShowShortcutsModal = useDeskStore((s) => s.setShowShortcutsModal);
  const analystName = useDeskStore((s) => s.analystName);
  const analystRole = useDeskStore((s) => s.analystRole);
  const sovereignStrictMode = useDeskStore((s) => s.sovereignStrictMode);
  const pushToast = useDeskStore((s) => s.pushToast);
  const [profileOpen, setProfileOpen] = useState(false);

  const queryClient = useQueryClient();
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

  const syncMut = useMutation({
    mutationFn: () => api.triggerSync(),
    onSuccess: (res) => {
      pushToast(res.message || "Synchronisation lancée.", "success");
      window.setTimeout(() => {
        queryClient.invalidateQueries({ queryKey: ["articles"] });
        queryClient.invalidateQueries({ queryKey: ["stats"] });
        queryClient.invalidateQueries({ queryKey: ["folders"] });
      }, 4000);
    },
    onError: (err: Error) => pushToast(err.message, "error"),
  });

  const localSearchRef = useRef<HTMLInputElement | null>(null);
  const inputRef = searchInputRef || localSearchRef;

  return (
    <header className="sticky top-0 z-40 border-b border-slate-800/90 bg-slate-950/95 backdrop-blur px-3 py-2">
      <div className="flex flex-wrap items-center gap-2.5 justify-between">
        {/* Gauche : Menu + Brand */}
        <div className="flex items-center gap-2 shrink-0">
          {activeSection === "desk" && (
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label="Afficher ou masquer la barre latérale"
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-800 bg-slate-900 text-slate-300 hover:bg-slate-800 hover:text-white transition-colors"
            >
              <Menu className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
          <button
            type="button"
            onClick={() => setActiveSection("desk")}
            className="flex items-center gap-2 rounded-lg px-1.5 py-1 text-left hover:bg-slate-900/80 transition-colors"
          >
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-sky-500 to-blue-700 text-white shadow-sm">
              <Shield className="h-4 w-4" aria-hidden="true" />
            </span>
            <span className="leading-tight">
              <span className="block text-sm font-extrabold tracking-wide text-slate-100">
                OPENVEILLE <span className="text-sky-400">V8.2</span>
              </span>
              <span className="block text-[10px] font-medium uppercase tracking-wider text-slate-400">
                Desk SDAT • OSINT &amp; Cyber
              </span>
            </span>
          </button>
        </div>

        {/* Centre : Navigation sections */}
        <nav aria-label="Navigation principale" className="flex items-center gap-1 overflow-x-auto py-0.5">
          {NAV_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeSection === tab.id;
            const badge =
              tab.id === "bulletin" && stats?.bookmarked_count
                ? stats.bookmarked_count
                : tab.id === "sources" && stats?.sources_active
                  ? stats.sources_active
                  : tab.id === "cyber" && ((cyberSummary?.advisories_matched ?? 0) + (cyberSummary?.surface_alerts_open ?? 0)) > 0
                    ? (cyberSummary?.advisories_matched ?? 0) + (cyberSummary?.surface_alerts_open ?? 0)
                    : null;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveSection(tab.id)}
                aria-current={active ? "page" : undefined}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
                  active
                    ? "bg-sky-500/20 text-sky-300 border border-sky-500/40"
                    : "text-slate-300 hover:bg-slate-800/80 hover:text-white border border-transparent"
                }`}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{tab.label}</span>
                {badge !== null && (
                  <span className="rounded-full bg-slate-800 px-1.5 py-0.2 text-[10px] font-bold text-slate-200">
                    {badge}
                  </span>
                )}
                {tab.id === "sources" && (stats?.sources_failing_count ?? 0) > 0 && (
                  <span
                    className="h-2 w-2 rounded-full bg-rose-500"
                    title={`${stats?.sources_failing_count} source(s) en panne ou coupe-circuit`}
                  />
                )}
                {tab.id === "ai" && aiStatus?.available && (
                  <span className="h-2 w-2 rounded-full bg-emerald-400" title="IA active" />
                )}
              </button>
            );
          })}
        </nav>

        {/* Droite : Actions rapides */}
        <div className="flex items-center gap-1.5 shrink-0">
          {sovereignStrictMode && (
            <button
              type="button"
              onClick={() => setActiveSection("cyber")}
              title="Mode Souverain Strict actif (zéro IA/traduction/tuile externe)"
              className="hidden lg:inline-flex items-center gap-1 rounded-lg border border-amber-500/50 bg-amber-950/45 px-2 py-1.5 text-[10px] font-extrabold uppercase tracking-wider text-amber-200 hover:bg-amber-900/50"
            >
              <Shield className="h-3 w-3 text-amber-400" aria-hidden="true" />
              Souverain
            </button>
          )}
          <div className="hidden xl:flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900/80 px-2.5 py-1.5 text-[11px] text-slate-300">
            <Activity className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            <span>{stats?.articles_24h ?? 0} / 24h</span>
          </div>

          <button
            type="button"
            onClick={() => syncMut.mutate()}
            disabled={syncMut.isPending}
            aria-label="Synchroniser les flux maintenant"
            title="Synchroniser tous les flux (r)"
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 text-xs font-semibold text-slate-200 hover:bg-slate-800 hover:text-white disabled:opacity-60 transition-colors"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncMut.isPending ? "animate-spin text-sky-400" : ""}`} aria-hidden="true" />
            <span className="hidden sm:inline">Actualiser</span>
          </button>

          <button
            type="button"
            onClick={() => setProfileOpen(true)}
            title="Changer votre profil opérateur SDAT (Analyste / Chef de Service)"
            className={`inline-flex h-9 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-semibold transition-colors ${
              analystRole === "chief"
                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                : "border-slate-800 bg-slate-900 text-slate-200 hover:bg-slate-800"
            }`}
          >
            {analystRole === "chief" ? (
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400 shrink-0" aria-hidden="true" />
            ) : (
              <UserCheck className="h-3.5 w-3.5 text-sky-400 shrink-0" aria-hidden="true" />
            )}
            <span className="hidden md:inline max-w-[110px] truncate">{analystName}</span>
          </button>

          <button
            type="button"
            onClick={() => setShowShortcutsModal(true)}
            aria-label="Aide des raccourcis clavier"
            title="Raccourcis clavier (?)"
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-800 bg-slate-900 text-slate-300 hover:bg-slate-800 hover:text-white transition-colors"
          >
            <HelpCircle className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Barre de recherche FTS5 & Filtres temporels (visible sur Desk) */}
      {activeSection === "desk" && (
        <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-slate-800/70 pt-2">
          <div className="relative flex-1 min-w-[220px]">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
              aria-hidden="true"
            />
            <label htmlFor="fts5-search-input" className="sr-only">
              Recherche plein texte FTS5 (FR, EN, Arabe, Amharique)
            </label>
            <input
              id="fts5-search-input"
              ref={inputRef}
              type="search"
              value={filters.search}
              onChange={(e) => setFilter("search", e.target.value)}
              placeholder='Rechercher FTS5 (ex: Djibouti OR "Doraleh" -football, جيبوتي)... (/)'
              className="w-full rounded-lg border border-slate-800 bg-slate-900/90 py-1.5 pl-9 pr-14 text-xs text-slate-100 placeholder:text-slate-400 focus:border-sky-500"
            />
            {filters.search ? (
              <button
                type="button"
                onClick={() => setFilter("search", "")}
                aria-label="Effacer la recherche"
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-white"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            ) : (
              <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 text-[10px] font-mono text-slate-400">
                FTS5
              </span>
            )}
          </div>

          {/* Périodes rapides */}
          <div role="group" aria-label="Période temporelle" className="flex items-center rounded-lg border border-slate-800 bg-slate-900 p-0.5">
            {PERIODS.map((p) => {
              const active = filters.period === p.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => setFilter("period", p.key)}
                  aria-pressed={active}
                  className={`rounded-md px-2.5 py-1 text-xs font-semibold transition-colors ${
                    active ? "bg-sky-600 text-white" : "text-slate-300 hover:text-white"
                  }`}
                >
                  {p.label}
                </button>
              );
            })}
          </div>
        </div>
      )}
      <ProfileModal open={profileOpen} onClose={() => setProfileOpen(false)} />
    </header>
  );
}

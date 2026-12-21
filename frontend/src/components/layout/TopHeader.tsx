import { useEffect, useRef, useState } from "react";
import {
  Activity,
  Bell,
  BookOpen,
  Briefcase,
  Clock,
  Command,
  Cpu,
  Globe2,
  HelpCircle,
  LayoutList,
  Lock,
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

type NavGroup = {
  id: string;
  label: string;
  items: Array<{ id: AppSection; label: string; icon: typeof Newspaper }>;
};

const NAV_GROUPS: NavGroup[] = [
  {
    id: "veille",
    label: "Veille",
    items: [
      { id: "desk", label: "Desk", icon: Newspaper },
      { id: "map", label: "Carte", icon: Globe2 },
      { id: "sitrep", label: "SITREP", icon: Radar },
      { id: "entities", label: "Cibles", icon: Users },
    ],
  },
  {
    id: "ops",
    label: "Investigation",
    items: [
      { id: "cyber", label: "Cyber & SOCMINT", icon: ShieldAlert },
      { id: "cases", label: "Dossiers", icon: Briefcase },
      { id: "bulletin", label: "Revue SDAT", icon: BookOpen },
    ],
  },
  {
    id: "sys",
    label: "Système",
    items: [
      { id: "sources", label: "Sources", icon: Rss },
      { id: "rules", label: "Alertes", icon: Bell },
      { id: "ai", label: "IA", icon: Cpu },
    ],
  },
];

function formatClocks(now: Date): { eat: string; utc: string } {
  try {
    const eat = new Intl.DateTimeFormat("fr-FR", {
      timeZone: "Africa/Djibouti",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(now);
    const utc = new Intl.DateTimeFormat("fr-FR", {
      timeZone: "UTC",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(now);
    return { eat, utc };
  } catch {
    const hh = String(now.getUTCHours()).padStart(2, "0");
    const mm = String(now.getUTCMinutes()).padStart(2, "0");
    const ss = String(now.getUTCSeconds()).padStart(2, "0");
    return { eat: `${hh}:${mm}:${ss}`, utc: `${hh}:${mm}:${ss}` };
  }
}

export function TopHeader({ searchInputRef }: { searchInputRef: React.RefObject<HTMLInputElement | null> }) {
  const activeSection = useDeskStore((s) => s.activeSection);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const setActiveCyberTab = useDeskStore((s) => s.setActiveCyberTab);
  const filters = useDeskStore((s) => s.filters);
  const setFilter = useDeskStore((s) => s.setFilter);
  const toggleSidebar = useDeskStore((s) => s.toggleSidebar);
  const density = useDeskStore((s) => s.density);
  const toggleDensity = useDeskStore((s) => s.toggleDensity);
  const setShowShortcutsModal = useDeskStore((s) => s.setShowShortcutsModal);
  const setShowCommandPalette = useDeskStore((s) => s.setShowCommandPalette);
  const analystName = useDeskStore((s) => s.analystName);
  const analystRole = useDeskStore((s) => s.analystRole);
  const sovereignStrictMode = useDeskStore((s) => s.sovereignStrictMode);
  const pushToast = useDeskStore((s) => s.pushToast);
  const [profileOpen, setProfileOpen] = useState(false);
  const [clocks, setClocks] = useState(() => formatClocks(new Date()));

  useEffect(() => {
    const timer = window.setInterval(() => {
      setClocks(formatClocks(new Date()));
    }, 1000);
    return () => window.clearInterval(timer);
  }, []);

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
  const auditValid = cyberSummary?.audit_chain_valid !== false;

  return (
    <header className="sticky top-0 z-40 shrink-0 bg-[#09101f]/95 backdrop-blur-md border-b border-slate-800/90 shadow-[0_6px_24px_rgba(2,6,23,0.45)]">
      {/* Liseré institutionnel souverain (2px discret) */}
      <div className="ov-gov-ribbon" aria-hidden="true" />

      {/* Niveau 1 : Bandeau de classification institutionnelle & télémétrie tactique */}
      <div className="hidden sm:flex items-center justify-between gap-3 border-b border-slate-800/70 bg-[#050914]/95 px-3.5 py-1 text-[10px]">
        <div className="flex items-center gap-2 min-w-0">
          <span className="inline-flex items-center gap-1.5 font-extrabold uppercase tracking-[0.14em] text-slate-300 truncate">
            <span className="h-1.5 w-1.5 rounded-full bg-[#6ab2e7] shrink-0" aria-hidden="true" />
            République de Djibouti · Police Nationale · SDAT
          </span>
          <span className="text-slate-700" aria-hidden="true">/</span>
          <span className="inline-flex items-center gap-1 rounded border border-amber-500/35 bg-amber-950/35 px-1.5 py-0.2 font-bold uppercase tracking-wider text-amber-200 shrink-0">
            <Lock className="h-2.5 w-2.5 text-amber-400" aria-hidden="true" />
            Diffusion Restreinte
          </span>
          {sovereignStrictMode && (
            <button
              type="button"
              onClick={() => {
                setActiveSection("cyber");
                setActiveCyberTab("opsec");
              }}
              className="inline-flex items-center gap-1 rounded border border-amber-400/50 bg-amber-500/20 px-1.5 py-0.2 font-extrabold uppercase tracking-wider text-amber-100 hover:bg-amber-500/30 shrink-0"
            >
              <Shield className="h-2.5 w-2.5" aria-hidden="true" />
              Souverain Strict
            </button>
          )}
        </div>

        <div className="flex items-center gap-3 shrink-0">
          {/* Horloge tactique bi-fuseau Djibouti EAT + UTC */}
          <div className="hidden md:flex items-center gap-1.5 ov-mono text-slate-300" title="Heure officielle Djibouti (EAT UTC+3) et heure universelle (UTC)">
            <Clock className="h-3 w-3 text-sky-400 shrink-0" aria-hidden="true" />
            <span className="font-semibold text-slate-100">{clocks.eat}</span>
            <span className="text-sky-400/90 font-bold">EAT</span>
            <span className="text-slate-700" aria-hidden="true">·</span>
            <span className="text-slate-400">{clocks.utc} UTC</span>
          </div>

          <button
            type="button"
            onClick={() => {
              setActiveSection("cyber");
              setActiveCyberTab("opsec");
            }}
            className={`hidden lg:inline-flex items-center gap-1 font-semibold transition-colors ${
              auditValid ? "text-emerald-300/90 hover:text-emerald-200" : "text-rose-300 hover:text-rose-200"
            }`}
            title="État de la chaîne cryptographique d'audit SHA-256"
          >
            <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden="true" />
            <span>{auditValid ? "SHA-256 OK" : "Alerte Audit"}</span>
          </button>

          <button
            type="button"
            onClick={toggleDensity}
            title={`Densité d'affichage actuelle : ${density === "compact" ? "Compact Ops" : "Confort"} (cliquer pour basculer)`}
            className="inline-flex items-center gap-1 rounded border border-slate-800 bg-slate-900/90 px-1.5 py-0.5 font-semibold text-slate-300 hover:border-slate-700 hover:text-white transition-colors"
          >
            <LayoutList className="h-2.5 w-2.5 text-sky-400" aria-hidden="true" />
            <span>{density === "compact" ? "Compact Ops" : "Confort"}</span>
          </button>

          <button
            type="button"
            onClick={() => setShowCommandPalette(true)}
            title="Ouvrir la Palette de Commandes (Ctrl+K)"
            className="inline-flex items-center gap-1 rounded border border-sky-500/35 bg-sky-950/40 px-2 py-0.5 font-semibold text-sky-200 hover:bg-sky-900/50 transition-colors"
          >
            <Command className="h-2.5 w-2.5 text-sky-400" aria-hidden="true" />
            <span>Commandes</span>
            <kbd className="ml-0.5 rounded bg-slate-950/90 px-1 font-mono text-[9px] text-slate-300">Ctrl+K</kbd>
          </button>
        </div>
      </div>

      {/* Niveau 2 : Barre de commandement principale (1 seule ligne propre, domaines groupés) */}
      <div className="flex items-center gap-2.5 justify-between px-3 py-1.5">
        {/* Gauche : Menu + Écusson OpenVeille */}
        <div className="flex items-center gap-2 shrink-0">
          {activeSection === "desk" && (
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label="Afficher ou masquer la barre latérale"
              title="Basculer le volet latéral ([)"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-800 bg-[#0d1629] text-slate-300 hover:bg-slate-800 hover:text-white transition-colors"
            >
              <Menu className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
          <button
            type="button"
            onClick={() => setActiveSection("desk")}
            className="flex items-center gap-2 rounded-lg px-1.5 py-0.5 text-left hover:bg-slate-900/80 transition-colors"
          >
            <span className="relative flex h-8 w-8 items-center justify-center rounded-lg border border-sky-400/40 bg-gradient-to-br from-[#0f294a] via-[#10203a] to-[#081224] text-sky-300 shadow-inner">
              <Shield className="h-4 w-4" aria-hidden="true" />
              <span className="absolute -bottom-0.5 -right-0.5 h-2 w-2 rounded-full border border-[#09101f] bg-emerald-400" aria-hidden="true" />
            </span>
            <span className="leading-tight">
              <span className="flex items-center gap-1.5 text-[13px] font-extrabold tracking-wider text-slate-100">
                <span>OPENVEILLE</span>
                <span className="rounded bg-sky-500/20 border border-sky-500/35 px-1 py-0.2 font-mono text-[9.5px] font-bold text-sky-300">
                  V9.5
                </span>
              </span>
              <span className="block text-[9.5px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                Centre Veille &amp; Cyber
              </span>
            </span>
          </button>
        </div>

        {/* Centre : Navigation structurée par domaine opérationnel avec fondu horizontal */}
        <nav
          aria-label="Navigation principale"
          className="ov-scroll-fade-x flex items-center gap-1 overflow-x-auto py-0.5 min-w-0"
        >
          {NAV_GROUPS.map((group, gIdx) => (
            <div key={group.id} className="flex items-center gap-0.5 shrink-0">
              {gIdx > 0 && (
                <span className="mx-1 h-4 w-px bg-slate-800 shrink-0" aria-hidden="true" />
              )}
              {group.items.map((tab) => {
                const Icon = tab.icon;
                const active = activeSection === tab.id;
                const badge =
                  tab.id === "bulletin" && stats?.bookmarked_count
                    ? stats.bookmarked_count
                    : tab.id === "sources" && stats?.sources_active
                      ? stats.sources_active
                      : tab.id === "cyber" &&
                          ((cyberSummary?.advisories_matched ?? 0) + (cyberSummary?.surface_alerts_open ?? 0)) > 0
                        ? (cyberSummary?.advisories_matched ?? 0) + (cyberSummary?.surface_alerts_open ?? 0)
                        : null;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setActiveSection(tab.id)}
                    aria-current={active ? "page" : undefined}
                    className={`relative inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-all whitespace-nowrap ${
                      active
                        ? "bg-sky-500/18 text-sky-200 border border-sky-400/45 shadow-[inset_0_1px_0_rgba(125,211,252,0.18)]"
                        : "text-slate-300 hover:bg-slate-800/75 hover:text-white border border-transparent"
                    }`}
                  >
                    <Icon
                      className={`h-3.5 w-3.5 shrink-0 ${active ? "text-sky-300" : "text-slate-400"}`}
                      aria-hidden="true"
                    />
                    <span>{tab.label}</span>
                    {badge !== null && (
                      <span
                        className={`ov-tabular rounded-full px-1.5 py-0.2 text-[10px] font-bold ${
                          active ? "bg-sky-500/30 text-sky-100" : "bg-slate-800/90 text-slate-200"
                        }`}
                      >
                        {badge}
                      </span>
                    )}
                    {tab.id === "sources" && (stats?.sources_failing_count ?? 0) > 0 && (
                      <span
                        className="h-1.5 w-1.5 rounded-full bg-rose-500"
                        title={`${stats?.sources_failing_count} source(s) en panne ou coupe-circuit`}
                      />
                    )}
                    {tab.id === "ai" && aiStatus?.available && (
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" title="IA active" />
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        {/* Droite : Télémétrie 24h + Synchronisation + Opérateur + Aide */}
        <div className="flex items-center gap-1.5 shrink-0">
          <div
            className="hidden 2xl:flex items-center gap-1.5 rounded-lg border border-slate-800 bg-[#0d1629] px-2.5 py-1.5 text-[11px] text-slate-300 ov-tabular"
            title="Volume de dépêches ingérées sur les dernières 24 heures"
          >
            <Activity className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            <span className="font-bold text-slate-100">{stats?.articles_24h ?? 0}</span>
            <span className="text-slate-400">/ 24h</span>
          </div>

          <button
            type="button"
            onClick={() => syncMut.mutate()}
            disabled={syncMut.isPending}
            aria-label="Synchroniser les flux maintenant"
            title="Synchroniser tous les flux (r)"
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-700/90 bg-[#0d1629] px-2.5 text-xs font-semibold text-slate-200 hover:bg-slate-800 hover:text-white disabled:opacity-60 transition-colors"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncMut.isPending ? "animate-spin text-sky-400" : ""}`} aria-hidden="true" />
            <span className="hidden xl:inline">Actualiser</span>
          </button>

          <button
            type="button"
            onClick={() => setProfileOpen(true)}
            title="Changer votre profil opérateur SDAT (Analyste / Chef de Service)"
            className={`inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-semibold transition-colors ${
              analystRole === "chief"
                ? "border-emerald-500/45 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                : "border-slate-800 bg-[#0d1629] text-slate-200 hover:bg-slate-800"
            }`}
          >
            {analystRole === "chief" ? (
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400 shrink-0" aria-hidden="true" />
            ) : (
              <UserCheck className="h-3.5 w-3.5 text-sky-400 shrink-0" aria-hidden="true" />
            )}
            <span className="hidden lg:inline max-w-[105px] truncate">{analystName}</span>
          </button>

          <button
            type="button"
            onClick={() => setShowShortcutsModal(true)}
            aria-label="Aide des raccourcis clavier"
            title="Raccourcis clavier (?)"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-800 bg-[#0d1629] text-slate-300 hover:bg-slate-800 hover:text-white transition-colors"
          >
            <HelpCircle className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Niveau 3 : Barre de recherche FTS5 & Fenêtre temporelle (Desk) */}
      {activeSection === "desk" && (
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-800/70 bg-[#070d1b]/90 px-3 py-1.5">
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
              className="w-full rounded-lg border border-slate-800 bg-[#0c1527] py-1.5 pl-9 pr-14 text-xs text-slate-100 placeholder:text-slate-400 focus:border-sky-500 transition-colors"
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
              <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded border border-slate-700/80 bg-slate-900 px-1.5 py-0.5 font-mono text-[9.5px] text-slate-400">
                FTS5 · /
              </span>
            )}
          </div>

          {/* Périodes rapides */}
          <div
            role="group"
            aria-label="Période temporelle"
            className="flex items-center rounded-lg border border-slate-800 bg-[#0c1527] p-0.5 ov-tabular"
          >
            {PERIODS.map((p) => {
              const active = filters.period === p.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => setFilter("period", p.key)}
                  aria-pressed={active}
                  className={`rounded-md px-2.5 py-1 text-xs font-semibold transition-colors ${
                    active ? "bg-sky-600 text-white shadow-sm" : "text-slate-300 hover:text-white"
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

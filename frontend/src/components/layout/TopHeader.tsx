import { useEffect, useRef, useState } from "react";
import {
  Command,
  LayoutList,
  Lock,
  PanelLeft,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { type AppSection, useDeskStore } from "../../stores/useDeskStore";

const PERIODS = [
  { key: "1h", label: "1h" },
  { key: "8h", label: "8h" },
  { key: "24h", label: "24h" },
  { key: "48h", label: "48h" },
  { key: "7d", label: "7j" },
  { key: "all", label: "Tout" },
];

const SECTION_LABELS: Record<AppSection, string> = {
  desk: "Desk",
  jarvis: "Jarvis · Copilote SDAT",
  map: "Carte tactique",
  cases: "Dossiers",
  cyber: "Cyber & SOCMINT",
  sitrep: "SITREP",
  entities: "Cibles",
  bulletin: "Revue SDAT",
  sources: "Sources",
  rules: "Alertes",
  ai: "Moteur IA",
};

function formatClocks(now: Date): { eat: string; utc: string } {
  try {
    const eat = new Intl.DateTimeFormat("fr-FR", {
      timeZone: "Africa/Djibouti",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(now);
    const utc = new Intl.DateTimeFormat("fr-FR", {
      timeZone: "UTC",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(now);
    return { eat, utc };
  } catch {
    const hh = String(now.getUTCHours()).padStart(2, "0");
    const mm = String(now.getUTCMinutes()).padStart(2, "0");
    return { eat: `${hh}:${mm}`, utc: `${hh}:${mm}` };
  }
}

/**
 * Barre supérieure unique (46px — Palantir Blueprint / Linear).
 * Zéro empilement de bandeaux : fil d'Ariane, recherche FTS5 / Ctrl+K, période, actualisation et horloge discrète.
 */
export function TopHeader({ searchInputRef }: { searchInputRef: React.RefObject<HTMLInputElement | null> }) {
  const activeSection = useDeskStore((s) => s.activeSection);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const setActiveCyberTab = useDeskStore((s) => s.setActiveCyberTab);
  const filters = useDeskStore((s) => s.filters);
  const setFilter = useDeskStore((s) => s.setFilter);
  const sidebarOpen = useDeskStore((s) => s.sidebarOpen);
  const toggleSidebar = useDeskStore((s) => s.toggleSidebar);
  const density = useDeskStore((s) => s.density);
  const toggleDensity = useDeskStore((s) => s.toggleDensity);
  const setShowCommandPalette = useDeskStore((s) => s.setShowCommandPalette);
  const sovereignStrictMode = useDeskStore((s) => s.sovereignStrictMode);
  const pushToast = useDeskStore((s) => s.pushToast);

  const [clocks, setClocks] = useState(() => formatClocks(new Date()));

  useEffect(() => {
    const timer = window.setInterval(() => setClocks(formatClocks(new Date())), 15_000);
    return () => window.clearInterval(timer);
  }, []);

  const queryClient = useQueryClient();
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
    <header className="h-[46px] shrink-0 z-30 border-b border-[#252a31] bg-[#111418] px-3 flex items-center justify-between gap-3">
      {/* Gauche : Bascule volet filtres (Desk) + Fil d'Ariane minimaliste */}
      <div className="flex items-center gap-2 shrink-0">
        {activeSection === "desk" && (
          <button
            type="button"
            onClick={toggleSidebar}
            aria-label="Afficher ou masquer les filtres et théâtres"
            aria-pressed={sidebarOpen}
            title="Filtres et théâtres ([)"
            className={`inline-flex h-7 w-7 items-center justify-center rounded-[4px] border transition-colors ${
              sidebarOpen
                ? "border-[#383e47] bg-[#252a31] text-[#f6f7f9]"
                : "border-[#2f343c] bg-[#1c2127] text-[#8f99a8] hover:text-[#f6f7f9]"
            }`}
          >
            <PanelLeft className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        )}

        <div className="flex items-center gap-1.5 text-xs">
          <span className="hidden sm:inline font-medium text-[#738091]">SDAT</span>
          <span className="hidden sm:inline text-[#383e47]" aria-hidden="true">/</span>
          <span className="font-semibold text-[#f6f7f9] whitespace-nowrap">
            {SECTION_LABELS[activeSection]}
          </span>
        </div>

        {sovereignStrictMode && (
          <button
            type="button"
            onClick={() => {
              setActiveSection("cyber");
              setActiveCyberTab("opsec");
            }}
            title="Mode Souverain Strict actif"
            className="inline-flex items-center gap-1 rounded-[4px] border border-[#c87619]/60 bg-[#2e2011] px-1.5 py-0.5 text-[10px] font-medium text-[#fbb360]"
          >
            <Lock className="h-2.5 w-2.5" aria-hidden="true" />
            <span>Souverain</span>
          </button>
        )}
      </div>

      {/* Centre : Recherche FTS5 sur Desk, ou barre Palette de Commandes sur les autres vues */}
      <div className="flex-1 max-w-xl min-w-0">
        {activeSection === "desk" ? (
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#738091]"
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
              placeholder='Rechercher FTS5 (ex: Djibouti OR "Doraleh" -football, جيبوتي)...'
              className="h-7 w-full rounded-[4px] border border-[#2f343c] bg-[#1c2127] pl-8 pr-12 text-xs text-[#f6f7f9] placeholder:text-[#738091] focus:border-[#4c90f0] transition-colors"
            />
            {filters.search ? (
              <button
                type="button"
                onClick={() => setFilter("search", "")}
                aria-label="Effacer la recherche"
                className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-[#8f99a8] hover:text-white"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            ) : (
              <kbd className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded border border-[#2f343c] bg-[#111418] px-1 font-mono text-[10px] text-[#738091]">
                /
              </kbd>
            )}
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setShowCommandPalette(true)}
            className="h-7 w-full max-w-md flex items-center justify-between gap-2 rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2.5 text-xs text-[#738091] hover:border-[#404854] hover:text-[#abb3bf] transition-colors"
          >
            <span className="flex items-center gap-2 truncate">
              <Search className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="truncate">Aller à un module, atelier SOCMINT ou rechercher...</span>
            </span>
            <kbd className="rounded border border-[#2f343c] bg-[#111418] px-1 font-mono text-[10px] text-[#8f99a8] shrink-0">
              Ctrl+K
            </kbd>
          </button>
        )}
      </div>

      {/* Droite : Fenêtre temporelle (Desk), Actualiser, Densité, Horloge discrète, Ctrl+K */}
      <div className="flex items-center gap-1.5 shrink-0">
        {activeSection === "desk" && (
          <div
            role="group"
            aria-label="Période temporelle"
            className="hidden lg:flex items-center rounded-[4px] border border-[#2f343c] bg-[#1c2127] p-0.5 ov-tabular"
          >
            {PERIODS.map((p) => {
              const active = filters.period === p.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => setFilter("period", p.key)}
                  aria-pressed={active}
                  className={`rounded-[3px] px-2 py-0.5 text-[11px] font-medium transition-colors ${
                    active ? "bg-[#2d72d2] text-white" : "text-[#8f99a8] hover:text-[#f6f7f9]"
                  }`}
                >
                  {p.label}
                </button>
              );
            })}
          </div>
        )}

        <button
          type="button"
          onClick={() => syncMut.mutate()}
          disabled={syncMut.isPending}
          aria-label="Synchroniser les flux maintenant"
          title="Synchroniser les flux (r)"
          className="inline-flex h-7 items-center gap-1.5 rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 text-xs font-medium text-[#dce0e5] hover:border-[#404854] hover:bg-[#252a31] disabled:opacity-50 transition-colors"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${syncMut.isPending ? "animate-spin text-[#4c90f0]" : "text-[#8f99a8]"}`} aria-hidden="true" />
          <span className="hidden xl:inline">Actualiser</span>
        </button>

        <button
          type="button"
          onClick={toggleDensity}
          title={`Densité : ${density === "compact" ? "Compact" : "Confort"}`}
          className="hidden sm:inline-flex h-7 items-center gap-1 rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 text-[11px] font-medium text-[#abb3bf] hover:border-[#404854] hover:text-[#f6f7f9] transition-colors"
        >
          <LayoutList className="h-3 w-3 text-[#738091]" aria-hidden="true" />
          <span>{density === "compact" ? "Compact" : "Confort"}</span>
        </button>

        <button
          type="button"
          onClick={() => setShowCommandPalette(true)}
          title="Palette de commandes (Ctrl+K)"
          aria-label="Ouvrir la palette de commandes"
          className="inline-flex h-7 items-center gap-1 rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 text-[11px] font-medium text-[#abb3bf] hover:border-[#404854] hover:text-[#f6f7f9] transition-colors"
        >
          <Command className="h-3 w-3 text-[#738091]" aria-hidden="true" />
          <span className="hidden 2xl:inline ov-mono text-[10px]">Ctrl+K</span>
        </button>

        <span
          className="hidden xl:inline-flex items-center gap-1 pl-1.5 ml-0.5 border-l border-[#252a31] ov-mono text-[11px] text-[#8f99a8]"
          title="Heure officielle Djibouti (EAT) et UTC"
        >
          <span className="text-[#dce0e5]">{clocks.eat}</span>
          <span className="text-[#738091]">EAT</span>
          <span className="text-[#383e47]">·</span>
          <span>{clocks.utc} UTC</span>
        </span>
      </div>
    </header>
  );
}

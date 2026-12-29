import { create } from "zustand";

export type AppSection = "desk" | "jarvis" | "map" | "cases" | "cyber" | "sitrep" | "entities" | "bulletin" | "sources" | "rules" | "ai";
export type CyberTab = "verify" | "socmint" | "videos" | "pivot" | "sanctions" | "radar" | "iocs" | "surface" | "evidence" | "opsec";
export type SourcesTab = "health" | "list" | "discover" | "webfeed" | "youtube" | "audio" | "monitors" | "catalog" | "opml";
export type LayoutMode = "cards" | "magazine" | "list";
export type DensityMode = "comfortable" | "compact";
export type AnalystRole = "analyst" | "chief";

function loadStoredDensity(): DensityMode {
  if (typeof window === "undefined") return "comfortable";
  try {
    return window.localStorage.getItem("openveille_sdat_density") === "compact" ? "compact" : "comfortable";
  } catch {
    return "comfortable";
  }
}

function loadStoredRailCollapsed(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem("openveille_sdat_rail_collapsed") === "1";
  } catch {
    return false;
  }
}

const INITIAL_DENSITY = loadStoredDensity();
const INITIAL_RAIL_COLLAPSED = loadStoredRailCollapsed();

function loadStoredActorName(): string {
  if (typeof window === "undefined") return "Admin SDAT";
  try {
    const raw = window.localStorage.getItem("openveille_sdat_actor");
    if (raw) {
      const parsed = JSON.parse(raw);
      if (typeof parsed?.name === "string" && parsed.name.trim()) {
        const stored = parsed.name.trim();
        // Migration douce de l'ancien libellé par défaut vers le mode Administrateur unique
        if (stored === "Analyste SDAT") return "Admin SDAT";
        return stored;
      }
    }
  } catch {
    // ignore storage errors
  }
  return "Admin SDAT";
}

const INITIAL_ACTOR_NAME = loadStoredActorName();

export interface ToastMessage {
  id: string;
  text: string;
  tone: "info" | "success" | "warning" | "error";
}

export interface DeskFilters {
  period: string;
  startDate: string;
  endDate: string;
  folderId: number | null;
  sourceId: number | null;
  source: string | null;
  keywordId: number | null;
  tagId: number | null;
  engine: string | null;
  search: string;
  bookmarkedOnly: boolean;
  unreadOnly: boolean;
  reliability: string;
  hasNote: boolean | null;
  entity: string | null;
  corroboratedOnly: boolean;
  clusterId: string | null;
}

const DEFAULT_FILTERS: DeskFilters = {
  period: "48h",
  startDate: "",
  endDate: "",
  folderId: null,
  sourceId: null,
  source: null,
  keywordId: null,
  tagId: null,
  engine: null,
  search: "",
  bookmarkedOnly: false,
  unreadOnly: false,
  reliability: "",
  hasNote: null,
  entity: null,
  corroboratedOnly: false,
  clusterId: null,
};

interface DeskState {
  activeSection: AppSection;
  activeCyberTab: CyberTab;
  activeSourcesTab: SourcesTab;
  filters: DeskFilters;
  layout: LayoutMode;
  density: DensityMode;
  railCollapsed: boolean;
  sidebarOpen: boolean;
  expandedFolders: number[];
  selectedArticleId: number | null;
  readerFullscreen: boolean;
  showShortcutsModal: boolean;
  showCommandPalette: boolean;
  activeEntityDossier: string | null;
  toasts: ToastMessage[];
  autoTranslateEnabled: boolean;
  showOriginalByArticle: Record<number, boolean>;
  analystName: string;
  analystRole: AnalystRole;
  chiefPinRequired: boolean;
  sovereignStrictMode: boolean;
  mediaProxyEnabled: boolean;
  setAnalystProfile: (name: string, role?: AnalystRole) => void;
  setServerActorState: (role: AnalystRole, chiefPinRequired: boolean) => void;
  setOpsecState: (sovereignStrictMode: boolean, mediaProxyEnabled: boolean) => void;

  setActiveSection: (section: AppSection) => void;
  setActiveCyberTab: (tab: CyberTab) => void;
  setActiveSourcesTab: (tab: SourcesTab) => void;
  setFilter: <K extends keyof DeskFilters>(key: K, value: DeskFilters[K]) => void;
  patchFilters: (patch: Partial<DeskFilters>) => void;
  resetAllFilters: (keepPeriod?: boolean) => void;
  setLayout: (layout: LayoutMode) => void;
  setDensity: (density: DensityMode) => void;
  toggleDensity: () => void;
  toggleRailCollapsed: () => void;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  toggleFolderExpanded: (folderId: number) => void;
  selectArticle: (id: number | null) => void;
  setReaderFullscreen: (fs: boolean) => void;
  setShowShortcutsModal: (open: boolean) => void;
  setShowCommandPalette: (open: boolean) => void;
  openEntityDossier: (canonicalName: string | null) => void;
  setAutoTranslateEnabled: (enabled: boolean) => void;
  toggleArticleOriginal: (articleId: number) => void;
  setArticleOriginal: (articleId: number, showOriginal: boolean) => void;
  pushToast: (text: string, tone?: ToastMessage["tone"]) => void;
  dismissToast: (id: string) => void;
}

export const useDeskStore = create<DeskState>((set) => ({
  activeSection: "desk",
  activeCyberTab: "verify",
  activeSourcesTab: "health",
  filters: { ...DEFAULT_FILTERS },
  layout: "cards",
  density: INITIAL_DENSITY,
  railCollapsed: INITIAL_RAIL_COLLAPSED,
  sidebarOpen: true,
  expandedFolders: [],
  selectedArticleId: null,
  readerFullscreen: false,
  showShortcutsModal: false,
  showCommandPalette: false,
  activeEntityDossier: null,
  toasts: [],
  autoTranslateEnabled: true,
  showOriginalByArticle: {},
  analystName: INITIAL_ACTOR_NAME,
  analystRole: "chief",
  chiefPinRequired: false,
  sovereignStrictMode: false,
  mediaProxyEnabled: true,

  setAnalystProfile: (name, role) => {
    const cleanName = name.trim() || "Admin SDAT";
    if (typeof window !== "undefined") {
      try {
        // Ne persister QUE le nom d'affichage (jamais le rôle privilégié dans localStorage)
        window.localStorage.setItem("openveille_sdat_actor", JSON.stringify({ name: cleanName }));
      } catch {
        // ignore storage errors
      }
    }
    set((state) => ({
      analystName: cleanName,
      analystRole: state.chiefPinRequired ? state.analystRole : role ?? "chief",
    }));
  },

  setServerActorState: (role, chiefPinRequired) =>
    set({
      analystRole: chiefPinRequired ? role : "chief",
      chiefPinRequired,
    }),

  setOpsecState: (sovereignStrictMode, mediaProxyEnabled) =>
    set({
      sovereignStrictMode,
      mediaProxyEnabled,
    }),

  setActiveSection: (activeSection) => set({ activeSection }),
  setActiveCyberTab: (activeCyberTab) => set({ activeCyberTab }),
  setActiveSourcesTab: (activeSourcesTab) => set({ activeSourcesTab }),

  setFilter: (key, value) =>
    set((state) => ({
      filters: { ...state.filters, [key]: value },
    })),

  patchFilters: (patch) =>
    set((state) => ({
      filters: { ...state.filters, ...patch },
    })),

  resetAllFilters: (keepPeriod = false) =>
    set((state) => ({
      filters: {
        ...DEFAULT_FILTERS,
        period: keepPeriod ? state.filters.period : "48h",
      },
    })),

  setLayout: (layout) => set({ layout }),
  setDensity: (density) => {
    if (typeof window !== "undefined") {
      try {
        window.localStorage.setItem("openveille_sdat_density", density);
      } catch {
        // ignore storage errors
      }
    }
    set({ density });
  },
  toggleDensity: () =>
    set((state) => {
      const next: DensityMode = state.density === "compact" ? "comfortable" : "compact";
      if (typeof window !== "undefined") {
        try {
          window.localStorage.setItem("openveille_sdat_density", next);
        } catch {
          // ignore storage errors
        }
      }
      return { density: next };
    }),
  toggleRailCollapsed: () =>
    set((state) => {
      const next = !state.railCollapsed;
      if (typeof window !== "undefined") {
        try {
          window.localStorage.setItem("openveille_sdat_rail_collapsed", next ? "1" : "0");
        } catch {
          // ignore storage errors
        }
      }
      return { railCollapsed: next };
    }),
  toggleSidebar: () => set((s) => ({ sidebarOpen: !s.sidebarOpen })),
  setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),

  toggleFolderExpanded: (folderId) =>
    set((state) => {
      const exists = state.expandedFolders.includes(folderId);
      return {
        expandedFolders: exists
          ? state.expandedFolders.filter((id) => id !== folderId)
          : [...state.expandedFolders, folderId],
      };
    }),

  selectArticle: (selectedArticleId) =>
    set((state) => ({
      selectedArticleId,
      readerFullscreen: selectedArticleId === null ? false : state.readerFullscreen,
    })),

  setReaderFullscreen: (readerFullscreen) => set({ readerFullscreen }),
  setShowShortcutsModal: (showShortcutsModal) => set({ showShortcutsModal }),
  setShowCommandPalette: (showCommandPalette) => set({ showCommandPalette }),
  openEntityDossier: (activeEntityDossier) => set({ activeEntityDossier }),

  setAutoTranslateEnabled: (autoTranslateEnabled) => set({ autoTranslateEnabled }),

  toggleArticleOriginal: (articleId) =>
    set((state) => ({
      showOriginalByArticle: {
        ...state.showOriginalByArticle,
        [articleId]: !state.showOriginalByArticle[articleId],
      },
    })),

  setArticleOriginal: (articleId, showOriginal) =>
    set((state) => ({
      showOriginalByArticle: {
        ...state.showOriginalByArticle,
        [articleId]: showOriginal,
      },
    })),

  pushToast: (text, tone = "info") => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    set((state) => ({ toasts: [...state.toasts.slice(-4), { id, text, tone }] }));
    window.setTimeout(() => {
      set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) }));
    }, 4200);
  },

  dismissToast: (id) => set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) })),
}));

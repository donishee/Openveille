import { create } from "zustand";

export type AppSection = "desk" | "map" | "cases" | "sitrep" | "entities" | "bulletin" | "sources" | "rules" | "ai";
export type LayoutMode = "cards" | "magazine" | "list";
export type AnalystRole = "analyst" | "chief";

function loadStoredActor(): { name: string; role: AnalystRole } {
  if (typeof window === "undefined") return { name: "Analyste SDAT", role: "analyst" };
  try {
    const raw = window.localStorage.getItem("openveille_sdat_actor");
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        name: typeof parsed?.name === "string" && parsed.name.trim() ? parsed.name.trim() : "Analyste SDAT",
        role: parsed?.role === "chief" ? "chief" : "analyst",
      };
    }
  } catch {
    // ignore storage errors
  }
  return { name: "Analyste SDAT", role: "analyst" };
}

const INITIAL_ACTOR = loadStoredActor();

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
  filters: DeskFilters;
  layout: LayoutMode;
  sidebarOpen: boolean;
  expandedFolders: number[];
  selectedArticleId: number | null;
  readerFullscreen: boolean;
  showShortcutsModal: boolean;
  activeEntityDossier: string | null;
  toasts: ToastMessage[];
  autoTranslateEnabled: boolean;
  showOriginalByArticle: Record<number, boolean>;
  analystName: string;
  analystRole: AnalystRole;
  setAnalystProfile: (name: string, role: AnalystRole) => void;

  setActiveSection: (section: AppSection) => void;
  setFilter: <K extends keyof DeskFilters>(key: K, value: DeskFilters[K]) => void;
  patchFilters: (patch: Partial<DeskFilters>) => void;
  resetAllFilters: (keepPeriod?: boolean) => void;
  setLayout: (layout: LayoutMode) => void;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  toggleFolderExpanded: (folderId: number) => void;
  selectArticle: (id: number | null) => void;
  setReaderFullscreen: (fs: boolean) => void;
  setShowShortcutsModal: (open: boolean) => void;
  openEntityDossier: (canonicalName: string | null) => void;
  setAutoTranslateEnabled: (enabled: boolean) => void;
  toggleArticleOriginal: (articleId: number) => void;
  setArticleOriginal: (articleId: number, showOriginal: boolean) => void;
  pushToast: (text: string, tone?: ToastMessage["tone"]) => void;
  dismissToast: (id: string) => void;
}

export const useDeskStore = create<DeskState>((set) => ({
  activeSection: "desk",
  filters: { ...DEFAULT_FILTERS },
  layout: "cards",
  sidebarOpen: true,
  expandedFolders: [],
  selectedArticleId: null,
  readerFullscreen: false,
  showShortcutsModal: false,
  activeEntityDossier: null,
  toasts: [],
  autoTranslateEnabled: true,
  showOriginalByArticle: {},
  analystName: INITIAL_ACTOR.name,
  analystRole: INITIAL_ACTOR.role,

  setAnalystProfile: (name, role) => {
    const cleanName = name.trim() || "Analyste SDAT";
    if (typeof window !== "undefined") {
      try {
        window.localStorage.setItem("openveille_sdat_actor", JSON.stringify({ name: cleanName, role }));
      } catch {
        // ignore storage errors
      }
    }
    set({ analystName: cleanName, analystRole: role });
  },

  setActiveSection: (activeSection) => set({ activeSection }),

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

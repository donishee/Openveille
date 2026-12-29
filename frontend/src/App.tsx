import { useEffect, useRef } from "react";
import { BookOpen, Globe2, Newspaper, Radar, ShieldAlert } from "lucide-react";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { BulletinAtelierView } from "./components/bulletin/BulletinAtelierView";
import { CasesView } from "./components/cases/CasesView";
import { CyberCtiView } from "./components/cyber/CyberCtiView";
import { FeedStream } from "./components/desk/FeedStream";
import { ReaderPane } from "./components/desk/ReaderPane";
import { EntitiesView } from "./components/entities/EntitiesView";
import { EntityDossierModal } from "./components/entities/EntityDossierModal";
import { JarvisCockpitView } from "./components/jarvis/JarvisCockpitView";
import { AppRail } from "./components/layout/AppRail";
import { Sidebar } from "./components/layout/Sidebar";
import { StatusFooter } from "./components/layout/StatusFooter";
import { TopHeader } from "./components/layout/TopHeader";
import { GeoMapView } from "./components/map/GeoMapView";
import { AiSettingsView } from "./components/settings/AiSettingsView";
import { RulesAndAlertsView } from "./components/settings/RulesAndAlertsView";
import { SourcesManagerView } from "./components/settings/SourcesManagerView";
import { SitrepView } from "./components/sitrep/SitrepView";
import { CommandPalette } from "./components/ui/CommandPalette";
import { ErrorBoundary } from "./components/ui/ErrorBoundary";
import { ShortcutsModal } from "./components/ui/ShortcutsModal";
import { ToastRegion } from "./components/ui/ToastRegion";
import { api } from "./api/client";
import { useKeyboardShortcuts } from "./hooks/useKeyboardShortcuts";
import { useDeskStore } from "./stores/useDeskStore";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 25_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

function OpenVeilleShell() {
  const activeSection = useDeskStore((s) => s.activeSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const setSidebarOpen = useDeskStore((s) => s.setSidebarOpen);
  const setServerActorState = useDeskStore((s) => s.setServerActorState);
  const setOpsecState = useDeskStore((s) => s.setOpsecState);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const lastHiddenAtRef = useRef<number | null>(null);
  const qc = useQueryClient();

  useKeyboardShortcuts(searchInputRef);

  useEffect(() => {
    let active = true;
    api
      .getWhoami()
      .then((info) => {
        if (active) {
          const pinReq = Boolean(info.chief_pin_required);
          setServerActorState(pinReq ? (info.role === "chief" ? "chief" : "analyst") : "chief", pinReq);
        }
      })
      .catch(() => {});
    api
      .getOpsecStatus()
      .then((opsec) => {
        if (active) {
          setOpsecState(Boolean(opsec.sovereign_strict_mode), Boolean(opsec.media_proxy_enabled));
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [setServerActorState, setOpsecState]);

  useEffect(() => {
    if (window.innerWidth < 1180) {
      setSidebarOpen(false);
    }
  }, [setSidebarOpen]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const rawId = params.get("article");
    if (rawId && /^\d+$/.test(rawId)) {
      const id = Number(rawId);
      if (id > 0) {
        setActiveSection("desk");
        selectArticle(id);
      }
    }
    const rawSection = params.get("section");
    if (
      rawSection &&
      ["desk", "jarvis", "map", "cases", "cyber", "sitrep", "entities", "bulletin", "sources", "rules", "ai"].includes(rawSection)
    ) {
      setActiveSection(rawSection as typeof activeSection);
    }
    const rawEntity = params.get("entity");
    if (rawEntity && rawEntity.trim()) {
      openEntityDossier(rawEntity.trim());
    }
  }, [selectArticle, openEntityDossier, setActiveSection]);

  useEffect(() => {
    const onVisibility = () => {
      if (document.hidden) {
        lastHiddenAtRef.current = Date.now();
      } else if (lastHiddenAtRef.current && Date.now() - lastHiddenAtRef.current > 60_000) {
        lastHiddenAtRef.current = null;
        qc.invalidateQueries({ queryKey: ["stats"] });
        qc.invalidateQueries({ queryKey: ["folders"] });
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [qc]);

  return (
    <div className="h-dvh flex bg-[#111418] text-[#dce0e5] overflow-hidden">
      {/* Rail vertical principal (OpenCTI / Palantir Blueprint) */}
      <AppRail />

      {/* Colonne de travail principale */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        <TopHeader searchInputRef={searchInputRef} />

        {activeSection === "desk" ? (
          <div className="flex-1 flex min-h-0 overflow-hidden relative">
            <Sidebar />
            <FeedStream />
            <ReaderPane />
          </div>
        ) : (
          <div className="flex-1 flex min-h-0 overflow-hidden">
            {activeSection === "jarvis" && <JarvisCockpitView />}
            {activeSection === "map" && <GeoMapView />}
            {activeSection === "cases" && <CasesView />}
            {activeSection === "cyber" && <CyberCtiView />}
            {activeSection === "sitrep" && <SitrepView />}
            {activeSection === "entities" && <EntitiesView />}
            {activeSection === "bulletin" && <BulletinAtelierView />}
            {activeSection === "sources" && <SourcesManagerView />}
            {activeSection === "rules" && <RulesAndAlertsView />}
            {activeSection === "ai" && <AiSettingsView />}
          </div>
        )}

        <StatusFooter />

        {/* Barre mobile (< md) */}
        <nav
          aria-label="Navigation mobile"
          className="md:hidden shrink-0 border-t border-[#252a31] bg-[#111418] px-2 pt-1.5 pb-[max(0.45rem,env(safe-area-inset-bottom))] grid grid-cols-5 gap-1"
        >
          {(
            [
              { id: "desk", label: "Desk", Icon: Newspaper },
              { id: "cyber", label: "Cyber", Icon: ShieldAlert },
              { id: "map", label: "Carte", Icon: Globe2 },
              { id: "sitrep", label: "SITREP", Icon: Radar },
              { id: "bulletin", label: "Revue", Icon: BookOpen },
            ] as const
          ).map(({ id, label, Icon }) => {
            const active = activeSection === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveSection(id)}
                className={`flex flex-col items-center justify-center rounded-[4px] py-1.5 text-[10px] font-medium ${
                  active ? "bg-[#252a31] text-[#f6f7f9]" : "text-[#8f99a8] hover:text-[#f6f7f9]"
                }`}
              >
                <Icon className="h-4 w-4 mb-0.5" aria-hidden="true" />
                <span>{label}</span>
              </button>
            );
          })}
        </nav>
      </div>

      <CommandPalette />
      <EntityDossierModal />
      <ShortcutsModal />
      <ToastRegion />
    </div>
  );
}

export default function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <OpenVeilleShell />
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

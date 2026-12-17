import { useEffect, useRef } from "react";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { BulletinAtelierView } from "./components/bulletin/BulletinAtelierView";
import { CasesView } from "./components/cases/CasesView";
import { FeedStream } from "./components/desk/FeedStream";
import { ReaderPane } from "./components/desk/ReaderPane";
import { EntitiesView } from "./components/entities/EntitiesView";
import { EntityDossierModal } from "./components/entities/EntityDossierModal";
import { Sidebar } from "./components/layout/Sidebar";
import { TopHeader } from "./components/layout/TopHeader";
import { GeoMapView } from "./components/map/GeoMapView";
import { AiSettingsView } from "./components/settings/AiSettingsView";
import { RulesAndAlertsView } from "./components/settings/RulesAndAlertsView";
import { SourcesManagerView } from "./components/settings/SourcesManagerView";
import { SitrepView } from "./components/sitrep/SitrepView";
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
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const lastHiddenAtRef = useRef<number | null>(null);
  const qc = useQueryClient();

  useKeyboardShortcuts(searchInputRef);

  // Synchroniser le rôle réel validé côté serveur (cookie PIN Chef ou mode ouvert) au chargement
  useEffect(() => {
    let active = true;
    api
      .getWhoami()
      .then((info) => {
        if (active) {
          setServerActorState(info.role === "chief" ? "chief" : "analyst", Boolean(info.chief_pin_required));
        }
      })
      .catch(() => {
        // Rester en mode analyste par défaut si hors-ligne
      });
    return () => {
      active = false;
    };
  }, [setServerActorState]);

  // Sur petit écran, replier la sidebar au démarrage pour dégager le flux
  useEffect(() => {
    if (window.innerWidth < 1024) {
      setSidebarOpen(false);
    }
  }, [setSidebarOpen]);

  // Support des liens profonds `?article=<id>` et `?entity=<nom>` envoyés par Telegram / Email / Webhook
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
    const rawEntity = params.get("entity");
    if (rawEntity && rawEntity.trim()) {
      openEntityDossier(rawEntity.trim());
    }
  }, [selectArticle, openEntityDossier, setActiveSection]);

  // Rafraîchissement non destructif uniquement après >60s d'absence (sans casser la pagination)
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
    <div className="h-dvh flex flex-col bg-slate-950 text-slate-100 overflow-hidden">
      <TopHeader searchInputRef={searchInputRef} />

      {activeSection === "desk" ? (
        <div className="flex-1 flex min-h-0 overflow-hidden relative">
          <Sidebar />
          <FeedStream />
          <ReaderPane />
        </div>
      ) : (
        <div className="flex-1 flex min-h-0 overflow-hidden">
          {activeSection === "map" && <GeoMapView />}
          {activeSection === "cases" && <CasesView />}
          {activeSection === "sitrep" && <SitrepView />}
          {activeSection === "entities" && <EntitiesView />}
          {activeSection === "bulletin" && <BulletinAtelierView />}
          {activeSection === "sources" && <SourcesManagerView />}
          {activeSection === "rules" && <RulesAndAlertsView />}
          {activeSection === "ai" && <AiSettingsView />}
        </div>
      )}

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
